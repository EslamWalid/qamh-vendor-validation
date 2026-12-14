# qamh-vendor-validation

Python service for Qamh Foods that reads supplier registrations (emails `.txt` and portal exports `.json`),
uses the **Gemini API** with structured output to extract the supplier's details, checks them **in code**
against rules R1-R11, looks up the vendor master through a **function-calling tool**, and writes an
approval-ready record or a rejection with clear reasons. **The model extracts; the code decides; a person at
Qamh approves every approved record.** All data is fictional.

## Setup (under 10 minutes)

```bash
git clone https://github.com/EslamWalid/qamh-vendor-validation.git && cd qamh-vendor-validation
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                    # then put your key in GEMINI_API_KEY=
# starter files: data/registrations/*, data/vendor_master.csv, data/validation_rules.md
```

1. Get a free key from Google AI Studio and put it in `.env` (the key is read only from the environment).
2. Tests (no API key needed): `pytest tests/test_validators.py` and `pytest tests/test_retries.py`.
3. Develop on 3 registrations: `python src/main.py --only REG-001 REG-003 REG-008`
4. Full run once (20 registrations, at most 60 requests): `python src/main.py`
   Reruns cost nothing because responses are cached in `out/cache/` (key = file content hash + prompt version).
   If the daily quota is low, run it on 2 days - the cache makes that safe.
5. Use another prompt: `python src/main.py --prompt-version extract_v1`

## Flow

```mermaid
flowchart LR
    A[data/registrations<br/>.txt / .json] --> B[Gemini: extract<br/>structured output<br/>Pydantic schema]
    B --> C[Gemini: function call<br/>lookup_vendor]
    C --> D[(vendor_master.csv)]
    D --> C
    B --> E[Rules in code<br/>R1-R7 validators.py]
    C --> F[Rules in code<br/>R8-R11 decide.py]
    E --> F
    F --> G[out/approved/REG-xxx.json]
    F --> H[out/rejected/REG-xxx.json]
    F --> I[out/run_summary.csv]
    B -. API failure .-> J[out/errors/REG-xxx.json]
    B --> L[logs/llm_calls.jsonl]
    C --> L
```

Per registration: request 1 = extraction, requests 2-3 = lookup tool (model calls `lookup_vendor`, the code runs it
and sends the result back; at most 3 tool rounds, and at most 3 requests per registration). If the model does not
call the tool with the extracted values, the code runs the lookup itself, so the decision never depends on the model.

## Layout

`src/llm_client.py` the only code that calls the model (retries, rate limit, cache, logging, cost) -
`src/schema.py` Pydantic schema - `src/validators.py` R1-R7 - `src/lookup_tool.py` `lookup_vendor` -
`src/decide.py` R8-R11 and output files - `src/main.py` the run - `prompts/` versioned prompts - `tests/`.

## Rule codes implemented

| Rule | Code | Type |
|---|---|---|
| R1 | `MISSING_FIELD:<field>` | Reject |
| R2 | `TAX_ID_INVALID` | Reject |
| R3 | `CR_INVALID` | Reject |
| R4 | `IBAN_INVALID` | Reject |
| R5 | `BANK_NAME_MISMATCH` | Reject |
| R6a | `MOBILE_INVALID` | Reject |
| R6b | `EMAIL_INVALID` | Reject |
| R6c | `FREE_EMAIL_DOMAIN` | Warning |
| R7 | `OUT_OF_SCOPE_CATEGORY` | Reject |
| R8 | `INCONSISTENT_DATA:<field>` | Reject |
| R9a | `DUPLICATE_TAX_ID` | Reject |
| R9b | `REACTIVATE_EXISTING` | Reject |
| R9c | `VENDOR_BLOCKED` | Reject |
| R9d | `DUPLICATE_IBAN` | Reject |
| R9e | `POSSIBLE_DUPLICATE_NAME` | Warning |
| R10 | `DUPLICATE_IN_BATCH` | Reject |
| R11 | `SUSPICIOUS_INSTRUCTION` | Warning |

## Reliability and cost

- 429 and 5xx errors are retried with backoff 2, 4, 8 s (max 4 attempts); 400 errors are not retried; the
  requests-per-minute limit in `config.json` is respected before every request.
- A registration that still fails is written to `out/errors/` and the run continues.
- Every model call (including each retry and each cache hit) is one line in `logs/llm_calls.jsonl`:
  time, registration ID, step, model, input/output tokens (thinking included), latency, attempt, status,
  cache hit, estimated cost in USD and EGP (1 USD = 50.00 EGP). Totals are printed at the end of a run.
- `run_summary.csv` and `docs/results.md` count tokens and cost **including** responses replayed from the cache
  (the original usage is stored in the cache file), so the numbers still describe the full 20-registration run.

## Known limits

- Only text and JSON registrations; no PDFs, images, mailboxes, emails or real vendor-master writes.
- Extraction quality depends on the model; the code cannot detect a value the model silently got wrong
  (only that it breaks a rule). Every approved record still needs a human check.
- `vendor_master.csv` columns are found by header names (vendor id, legal name, trade name, tax id, iban, status);
  rename them in `src/lookup_tool.py` if your file uses other headers.
- The cache key is file content + prompt version (not the model name): delete `out/cache/` after changing model.
- A registration whose extraction JSON is invalid is sent to `out/errors/` (no re-ask, to protect the request budget).
- Free-tier content may be used by Google; never send real supplier data to the free tier.
