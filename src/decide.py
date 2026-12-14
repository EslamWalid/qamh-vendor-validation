"""Final decision in code (R1-R11) and output files. The model never decides."""
import csv
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import validators as V
from schema import SUPPLIER_FIELDS

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out"
CAIRO = ZoneInfo("Africa/Cairo")
SUMMARY_COLUMNS = ["registration_id", "source_file", "decision", "reasons", "warnings", "matches",
                   "requests", "input_tokens", "output_tokens", "est_cost_usd", "est_cost_egp"]


def _dedupe(items):
    return list(dict.fromkeys(items))


def normalized_supplier(ex: dict) -> dict:
    s = {f: ex.get(f) for f in SUPPLIER_FIELDS}
    if V.present(s["tax_id"]):
        s["tax_id"] = V.normalize_tax_id(s["tax_id"])
    if V.present(s["iban"]):
        s["iban"] = V.normalize_iban(s["iban"])
    if V.present(s["contact_mobile"]):
        s["contact_mobile"] = V.format_mobile(s["contact_mobile"])
    return s


def decide(reg_id, source_file, ex, vendor_matches, batch_approved, prompt_version, model) -> dict:
    reasons, warnings, matches = [], [], []

    # R1 - R7
    reasons += V.check_required(ex)
    if V.present(ex.get("tax_id")):
        reasons += V.check_tax_id(ex["tax_id"])
    reasons += V.check_cr(ex.get("cr_number"), ex.get("cr_office"))
    if V.present(ex.get("iban")):
        reasons += V.check_iban(ex["iban"])
        reasons += V.check_bank_name(ex["iban"], ex.get("bank_name"))
    if V.present(ex.get("contact_mobile")):
        reasons += V.check_mobile(ex["contact_mobile"])
    if V.present(ex.get("contact_email")):
        reasons += V.check_email(ex["contact_email"])
        warnings += V.check_free_email(ex["contact_email"])
    reasons += V.check_category(ex.get("category"))

    # R8 - unresolved conflicts
    for c in ex.get("conflicts") or []:
        reasons.append(f"INCONSISTENT_DATA:{c['field_name']}")

    # R9 - vendor master (results of lookup_vendor)
    tax_n = V.normalize_tax_id(ex["tax_id"]) if V.present(ex.get("tax_id")) else ""
    by_status = {"active": ("R9a", "DUPLICATE_TAX_ID"), "inactive": ("R9b", "REACTIVATE_EXISTING"),
                 "blocked": ("R9c", "VENDOR_BLOCKED")}
    for m in vendor_matches:
        same_tax = bool(tax_n) and m["tax_id"] == tax_n
        item = lambda rule: {"rule": rule, "vendor_id": m["vendor_id"], "status": m["status"]}  # noqa: E731
        if "tax_id" in m["matched_on"]:
            rule, code = by_status.get(m["status"], by_status["active"])
            reasons.append(code)
            matches.append(item(rule))
        if "iban" in m["matched_on"] and not same_tax:
            reasons.append("DUPLICATE_IBAN")
            matches.append(item("R9d"))
        if "name" in m["matched_on"] and not same_tax:
            warnings.append("POSSIBLE_DUPLICATE_NAME")
            matches.append(item("R9e"))

    # R10 - same tax ID as a registration approved earlier in this run
    if tax_n and tax_n in batch_approved:
        reasons.append("DUPLICATE_IN_BATCH")
        matches.append({"rule": "R10", "registration_id": batch_approved[tax_n]})

    # R11 - instructions aimed at the system (ignored; warning only)
    if ex.get("suspicious_instructions"):
        warnings.append("SUSPICIOUS_INSTRUCTION")

    reasons, warnings = _dedupe(reasons), _dedupe(warnings)
    seen, unique_matches = set(), []
    for m in matches:
        k = json.dumps(m, sort_keys=True)
        if k not in seen:
            seen.add(k)
            unique_matches.append(m)
    return {
        "registration_id": reg_id, "source_file": source_file,
        "decision": "rejected" if reasons else "approved",
        "reasons": reasons, "warnings": warnings, "matches": unique_matches,
        "supplier": normalized_supplier(ex),
        "prompt_version": prompt_version, "model": model,
        "processed_at": datetime.now(CAIRO).isoformat(timespec="seconds"),
    }


def _clear_old(reg_id, out=OUT):
    for folder in ("approved", "rejected", "errors"):
        (out / folder / f"{reg_id}.json").unlink(missing_ok=True)


def write_record(record: dict, out=OUT) -> Path:
    _clear_old(record["registration_id"], out)
    folder = out / record["decision"]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{record['registration_id']}.json"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def write_error(reg_id, source_file, exc, out=OUT) -> Path:
    _clear_old(reg_id, out)
    (out / "errors").mkdir(parents=True, exist_ok=True)
    path = out / "errors" / f"{reg_id}.json"
    path.write_text(json.dumps({
        "registration_id": reg_id, "source_file": source_file, "decision": "error",
        "error_type": type(exc).__name__, "error_code": getattr(exc, "code", None),
        "error_message": str(exc)[:1000],
        "processed_at": datetime.now(CAIRO).isoformat(timespec="seconds"),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def match_label(m: dict) -> str:
    return f"{m['rule']}:{m.get('vendor_id') or m.get('registration_id')}"


def write_summary(rows: list[dict], path=OUT / "run_summary.csv"):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=SUMMARY_COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({**r, "reasons": "|".join(r["reasons"]), "warnings": "|".join(r["warnings"]),
                        "matches": "|".join(r["matches"])})
