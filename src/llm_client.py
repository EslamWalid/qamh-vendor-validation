"""The ONLY module that calls the model (google-genai SDK).

Reads model, timeout, rate limit, retry settings and prices from config.json; retries 429/5xx with
exponential backoff; waits to respect requests-per-minute; caches responses by file content +
prompt version; writes one JSON line per call to logs/llm_calls.jsonl.
"""
import json
import logging
import os
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import lookup_tool
from schema import Extraction

ROOT = Path(__file__).resolve().parent.parent
CAIRO = ZoneInfo("Africa/Cairo")
LOG = logging.getLogger("llm_client")


def load_config(path=None) -> dict:
    with open(path or ROOT / "config.json", encoding="utf-8") as f:
        return json.load(f)


# ---------- retries (pure, so it can be tested with fakes) ----------
def is_retryable(exc) -> bool:
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code == 429 or code >= 500
    return "timeout" in type(exc).__name__.lower()  # network timeouts; 400s are never retried


def call_with_retries(fn, max_attempts=4, delays=(2, 4, 8), sleep=time.sleep, on_attempt=None):
    """Call fn(); on 429/5xx wait delays[attempt-1] seconds and try again."""
    for attempt in range(1, max_attempts + 1):
        start = time.monotonic()
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001
            ms = int((time.monotonic() - start) * 1000)
            will_retry = is_retryable(exc) and attempt < max_attempts
            if on_attempt:
                on_attempt(attempt, "retry" if will_retry else "error", ms, None, exc)
            if not will_retry:
                raise
            sleep(delays[min(attempt - 1, len(delays) - 1)])
            continue
        if on_attempt:
            on_attempt(attempt, "ok", int((time.monotonic() - start) * 1000), result, None)
        return result


def usage_from(response) -> tuple[int, int]:
    """(input_tokens, output_tokens) - thinking tokens count as output."""
    um = getattr(response, "usage_metadata", None)
    if um is None:
        return 0, 0
    inp = (um.prompt_token_count or 0) + (getattr(um, "tool_use_prompt_token_count", 0) or 0)
    out = (um.candidates_token_count or 0) + (getattr(um, "thoughts_token_count", 0) or 0)
    return inp, out


class LLMClient:
    def __init__(self, config: dict, root: Path = ROOT, sleep=time.sleep):
        self.cfg = config
        self.root = Path(root)
        self.sleep = sleep
        self._client = None
        self._last_request = None
        self.per_reg: dict[str, dict] = {}
        self.log_path = self.root / "logs" / "llm_calls.jsonl"
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        (self.root / "out" / "cache").mkdir(parents=True, exist_ok=True)

    # ----- cost / stats / logging -----
    def cost(self, input_tokens: int, output_tokens: int) -> tuple[float, float]:
        p = self.cfg["prices"]
        usd = (input_tokens * p["input_usd_per_million_tokens"]
               + output_tokens * p["output_usd_per_million_tokens"]) / 1_000_000
        return usd, usd * self.cfg["exchange_rate_egp_per_usd"]

    def stats(self, reg_id: str) -> dict:
        return self.per_reg.setdefault(reg_id, {
            "requests": 0, "input_tokens": 0, "output_tokens": 0,   # real API requests this run
            "cached_requests": 0, "cached_in": 0, "cached_out": 0,  # original usage replayed from cache
        })

    def totals(self) -> dict:
        t = {k: 0 for k in ("requests", "input_tokens", "output_tokens", "cached_requests", "cached_in", "cached_out")}
        for s in self.per_reg.values():
            for k in t:
                t[k] += s[k]
        usd, egp = self.cost(t["input_tokens"], t["output_tokens"])
        eq_usd, eq_egp = self.cost(t["input_tokens"] + t["cached_in"], t["output_tokens"] + t["cached_out"])
        t.update(cost_usd=usd, cost_egp=egp, equivalent_cost_usd=eq_usd, equivalent_cost_egp=eq_egp)
        return t

    def _log(self, reg_id, step, inp, out, ms, attempt, status, cache_hit):
        usd, egp = self.cost(inp, out)
        line = {
            "time": datetime.now(CAIRO).isoformat(timespec="seconds"), "registration_id": reg_id,
            "step": step, "model": self.cfg["model"], "input_tokens": inp, "output_tokens": out,
            "latency_ms": ms, "attempt": attempt, "status": status, "cache_hit": cache_hit,
            "est_cost_usd": round(usd, 8), "est_cost_egp": round(egp, 8),
        }
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")

    # ----- one model call -----
    def _get_client(self):
        if self._client is None:
            from google import genai
            from google.genai import types
            key = os.environ.get("GEMINI_API_KEY")
            if not key:
                raise RuntimeError("GEMINI_API_KEY is not set (copy .env.example to .env)")
            self._client = genai.Client(
                api_key=key,
                http_options=types.HttpOptions(timeout=int(self.cfg["timeout_seconds"] * 1000)),
            )
        return self._client

    def _throttle(self):
        gap = 60.0 / self.cfg["requests_per_minute"]
        if self._last_request is not None:
            wait = self._last_request + gap - time.monotonic()
            if wait > 0:
                self.sleep(wait)
        self._last_request = time.monotonic()

    def generate(self, reg_id: str, step: str, contents, gen_config):
        def do_request():
            self._throttle()
            return self._get_client().models.generate_content(
                model=self.cfg["model"], contents=contents, config=gen_config)

        def on_attempt(attempt, status, ms, response, exc):
            inp, out = usage_from(response) if response is not None else (0, 0)
            s = self.stats(reg_id)
            s["requests"] += 1
            s["input_tokens"] += inp
            s["output_tokens"] += out
            label = "ok" if status == "ok" else f"{status}_{getattr(exc, 'code', type(exc).__name__)}"
            self._log(reg_id, step, inp, out, ms, attempt, label, False)

        return call_with_retries(
            do_request, self.cfg["max_attempts"], self.cfg["backoff_seconds"], self.sleep, on_attempt)

    def _cache_hit(self, reg_id, step, usage):
        s = self.stats(reg_id)
        s["cached_requests"] += usage["requests"]
        s["cached_in"] += usage["input_tokens"]
        s["cached_out"] += usage["output_tokens"]
        self._log(reg_id, step, 0, 0, 0, 0, "cache_hit", True)

    def _cache_path(self, content_hash, prompt_version, step) -> Path:
        return self.root / "out" / "cache" / f"{content_hash[:16]}_{prompt_version}_{step}.json"

    def _usage_since(self, reg_id, before) -> dict:
        s = self.stats(reg_id)
        return {"requests": s["requests"] - before[0], "input_tokens": s["input_tokens"] - before[1],
                "output_tokens": s["output_tokens"] - before[2]}

    # ----- step 1: structured extraction -----
    def extract(self, reg_id, text, content_hash, prompt_version) -> dict:
        path = self._cache_path(content_hash, prompt_version, "extract")
        if path.exists():
            cached = json.loads(path.read_text(encoding="utf-8"))
            self._cache_hit(reg_id, "extract", cached["usage"])
            return cached["extraction"]

        from google.genai import types
        prompt = (self.root / "prompts" / f"{prompt_version}.txt").read_text(encoding="utf-8")
        s = self.stats(reg_id)
        before = (s["requests"], s["input_tokens"], s["output_tokens"])
        response = self.generate(
            reg_id, "extract", [f"<registration>\n{text}\n</registration>"],
            types.GenerateContentConfig(
                system_instruction=prompt, response_mime_type="application/json",
                response_schema=Extraction, temperature=0.0))
        extraction = Extraction.model_validate_json(response.text).model_dump()
        usage = self._usage_since(reg_id, before)
        usage["requests"] = 1  # logical requests (retries are visible in the log)
        path.write_text(json.dumps({"extraction": extraction, "usage": usage,
                                    "model": self.cfg["model"], "prompt_version": prompt_version},
                                   ensure_ascii=False, indent=2), encoding="utf-8")
        return extraction

    # ----- step 2: function calling (lookup_vendor) -----
    def _tool(self):
        from google.genai import types
        spec = lookup_tool.TOOL_SPEC
        return types.Tool(function_declarations=[types.FunctionDeclaration(
            name=spec["name"], description=spec["description"],
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={k: types.Schema(type=types.Type.STRING, description=v)
                            for k, v in spec["properties"].items()}))])

    def _run_tool_rounds(self, reg_id, extraction) -> tuple[list, dict]:
        from google.genai import types
        s = self.stats(reg_id)
        before = (s["requests"], s["input_tokens"], s["output_tokens"])
        tool = self._tool()
        ask = {k: extraction.get(k) for k in ("tax_id", "iban", "legal_name")}
        contents = [types.Content(role="user", parts=[types.Part.from_text(text=(
            "Check this extracted supplier against the vendor master by calling lookup_vendor with its "
            "tax_id, iban and legal_name (as name), exactly as given. Do not change the values.\n"
            + json.dumps(ask, ensure_ascii=False)))])]
        calls, calls_left, logical = [], self.cfg["max_requests_per_registration"] - 1, 0
        for rnd in range(self.cfg["max_tool_rounds"]):
            if calls_left <= 0:  # request budget per registration
                break
            calls_left -= 1
            mode = (types.FunctionCallingConfigMode.ANY if rnd == 0
                    else types.FunctionCallingConfigMode.AUTO)
            response = self.generate(reg_id, "lookup", contents, types.GenerateContentConfig(
                tools=[tool], temperature=0.0,
                tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode=mode)),
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True)))
            logical += 1
            function_calls = response.function_calls or []
            if not function_calls:
                break
            contents.append(response.candidates[0].content)
            parts = []
            for fc in function_calls:
                args = dict(fc.args or {})
                calls.append({"name": fc.name, "args": args})
                parts.append(types.Part.from_function_response(
                    name=fc.name, response={"matches": self._execute(fc.name, args)}))
            contents.append(types.Content(role="user", parts=parts))
        usage = self._usage_since(reg_id, before)
        usage["requests"] = logical
        return calls, usage

    @staticmethod
    def _execute(name, args) -> list:
        if name != "lookup_vendor":
            return []
        allowed = {k: args.get(k) for k in ("tax_id", "iban", "name")}
        return lookup_tool.lookup_vendor(**allowed)

    def lookup(self, reg_id, extraction, content_hash, prompt_version) -> list[dict]:
        """Let the model call lookup_vendor; the code runs the call. Falls back to a direct
        lookup if the model asked for different values than the ones extracted."""
        path = self._cache_path(content_hash, prompt_version, "lookup")
        if path.exists():
            cached = json.loads(path.read_text(encoding="utf-8"))
            calls = cached["tool_calls"]
            self._cache_hit(reg_id, "lookup", cached["usage"])
        else:
            calls, usage = self._run_tool_rounds(reg_id, extraction)
            path.write_text(json.dumps({"tool_calls": calls, "usage": usage, "model": self.cfg["model"],
                                        "prompt_version": prompt_version}, ensure_ascii=False, indent=2),
                            encoding="utf-8")
        expected = lookup_tool.norm_args(extraction.get("tax_id"), extraction.get("iban"),
                                         extraction.get("legal_name"))
        for call in calls:
            a = call["args"]
            if call["name"] == "lookup_vendor" and lookup_tool.norm_args(
                    a.get("tax_id"), a.get("iban"), a.get("name")) == expected:
                return self._execute("lookup_vendor", a)
        LOG.warning("%s: model did not call lookup_vendor with the extracted values; running it in code", reg_id)
        return lookup_tool.lookup_vendor(extraction.get("tax_id"), extraction.get("iban"),
                                         extraction.get("legal_name"))
