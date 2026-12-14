"""Run the vendor validation service: python src/main.py [--only REG-001 REG-003]"""
import argparse
import hashlib
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dotenv import load_dotenv  # noqa: E402

import decide  # noqa: E402
from llm_client import LLMClient, load_config  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TAIL_MARKER = "## 3. Prompt changes"
TAIL_DEFAULT = (TAIL_MARKER + " (extract_v1 -> extract_v2)\n\n"
                "_Fill in after the real run: 3 cases where extract_v1 got something wrong, what the "
                "model returned, and what you changed in the prompt or the code._\n")


def write_results_md(rows, client, cfg, path):
    t = client.totals()
    n = len(rows)
    per_reg = t["equivalent_cost_usd"] / n if n else 0
    monthly = per_reg * cfg["monthly_registrations"]
    lines = [
        "# Results", "",
        f"Model: `{cfg['model']}` - prompt: `{cfg['prompt_version']}` - prices read on "
        f"{cfg['prices']['read_on']} (input ${cfg['prices']['input_usd_per_million_tokens']}/1M, "
        f"output ${cfg['prices']['output_usd_per_million_tokens']}/1M, thinking counted as output).", "",
        "## 1. One row per registration", "",
        "| Registration | Decision | Reasons | Warnings | Matches | Requests | Tokens (in/out) | Cost USD |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append("| {registration_id} | {decision} | {reasons} | {warnings} | {matches} | {requests} | "
                     "{input_tokens}/{output_tokens} | {est_cost_usd} |".format(
                         **{**r, "reasons": ", ".join(r["reasons"]) or "-",
                            "warnings": ", ".join(r["warnings"]) or "-",
                            "matches": ", ".join(r["matches"]) or "-"}))
    tin, tout = t["input_tokens"] + t["cached_in"], t["output_tokens"] + t["cached_out"]
    lines += [
        "", "## 2. Run totals", "",
        f"- Requests needed for {n} registrations: {t['requests'] + t['cached_requests']} "
        f"(real API requests in the last run: {t['requests']}, replayed from cache: {t['cached_requests']})",
        f"- Tokens: {tin} input, {tout} output (thinking included)",
        f"- Estimated cost: ${t['equivalent_cost_usd']:.6f} = {t['equivalent_cost_egp']:.4f} EGP "
        f"(1 USD = {cfg['exchange_rate_egp_per_usd']:.2f} EGP)",
        f"- Monthly estimate for {cfg['monthly_registrations']} registrations at paid-tier prices: "
        f"${monthly:.4f} = {monthly * cfg['exchange_rate_egp_per_usd']:.2f} EGP", "",
    ]
    tail = TAIL_DEFAULT
    if path.exists():
        old = path.read_text(encoding="utf-8")
        if TAIL_MARKER in old:
            tail = old[old.index(TAIL_MARKER):]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n" + tail, encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="*", help="registration IDs, e.g. REG-001 REG-003")
    parser.add_argument("--prompt-version", help="overrides prompt_version in config.json")
    parser.add_argument("--config", default=None)
    args = parser.parse_args(argv)

    load_dotenv(ROOT / ".env")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    cfg = load_config(args.config)
    if args.prompt_version:
        cfg["prompt_version"] = args.prompt_version
    client = LLMClient(cfg)

    files = sorted(p for p in (ROOT / "data" / "registrations").iterdir()
                   if p.suffix.lower() in (".txt", ".json"))  # file-name order (R10)
    if args.only:
        files = [p for p in files if p.stem in set(args.only)]

    rows, batch_approved = [], {}
    for path in files:
        reg_id = path.stem
        stats_before = None
        try:
            raw = path.read_bytes()
            content_hash = hashlib.sha256(raw).hexdigest()
            text = raw.decode("utf-8")
            extraction = client.extract(reg_id, text, content_hash, cfg["prompt_version"])
            matches = client.lookup(reg_id, extraction, content_hash, cfg["prompt_version"])
            record = decide.decide(reg_id, path.name, extraction, matches, batch_approved,
                                   cfg["prompt_version"], cfg["model"])
            decide.write_record(record)
            if record["decision"] == "approved" and record["supplier"]["tax_id"]:
                batch_approved[record["supplier"]["tax_id"]] = reg_id
            decision, reasons, warnings = record["decision"], record["reasons"], record["warnings"]
            match_labels = [decide.match_label(m) for m in record["matches"]]
        except Exception as exc:  # noqa: BLE001 - one bad registration must not stop the run
            logging.error("%s failed: %s: %s", reg_id, type(exc).__name__, exc)
            decide.write_error(reg_id, path.name, exc)
            decision, reasons, warnings, match_labels = "error", [f"{type(exc).__name__}"], [], []
        s = client.stats(reg_id)
        in_tok, out_tok = s["input_tokens"] + s["cached_in"], s["output_tokens"] + s["cached_out"]
        usd, egp = client.cost(in_tok, out_tok)
        rows.append({"registration_id": reg_id, "source_file": path.name, "decision": decision,
                     "reasons": reasons, "warnings": warnings, "matches": match_labels,
                     "requests": s["requests"] + s["cached_requests"], "input_tokens": in_tok,
                     "output_tokens": out_tok, "est_cost_usd": f"{usd:.6f}", "est_cost_egp": f"{egp:.6f}"})
        print(f"{reg_id}: {decision} {reasons} {warnings}")

    decide.write_summary(rows, ROOT / "out" / "run_summary.csv")
    if not args.only:
        write_results_md(rows, client, cfg, ROOT / "docs" / "results.md")

    t = client.totals()
    print("\n=== Run totals ===")
    print(f"API requests this run : {t['requests']} (cache replays: {t['cached_requests']})")
    print(f"Tokens this run       : {t['input_tokens']} in / {t['output_tokens']} out")
    print(f"Est. cost this run    : ${t['cost_usd']:.6f} = {t['cost_egp']:.4f} EGP")
    print(f"Est. cost incl. cache : ${t['equivalent_cost_usd']:.6f} = {t['equivalent_cost_egp']:.4f} EGP")


if __name__ == "__main__":
    main()
