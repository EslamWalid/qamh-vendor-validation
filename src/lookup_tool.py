"""lookup_vendor(tax_id, iban, name): search vendor_master.csv with normalized values."""
import csv
import difflib
import re
from pathlib import Path

from validators import normalize_iban, normalize_tax_id, present

MASTER_PATH = Path(__file__).resolve().parent.parent / "data" / "vendor_master.csv"
_STOP_WORDS = {"sae", "llc", "co", "company", "trading", "for", "el", "al", "and"}
_cache: dict = {}

# What the model sees (declared as a function in llm_client.py)
TOOL_SPEC = {
    "name": "lookup_vendor",
    "description": (
        "Search the Qamh Foods vendor master for existing suppliers that match a tax ID, an IBAN "
        "or a company name. Returns every match with vendor_id, legal_name and status."
    ),
    "properties": {
        "tax_id": "Tax ID of the new supplier exactly as extracted, or empty string if unknown",
        "iban": "IBAN of the new supplier exactly as extracted, or empty string if unknown",
        "name": "Legal name of the new supplier exactly as extracted, or empty string if unknown",
    },
}


def normalize_name(value) -> str:  # section 3.4
    s = str(value).lower().replace("&", " and ")
    s = re.sub(r"s\.\s*a\.\s*e\.?", " sae ", s)
    s = re.sub(r"[^\w\s]|_", " ", s)
    return " ".join(w for w in s.split() if w not in _STOP_WORDS)


def names_match(a, b) -> bool:
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return False
    return na == nb or difflib.SequenceMatcher(None, na, nb).ratio() >= 0.90


def norm_args(tax_id=None, iban=None, name=None) -> tuple:
    return (
        normalize_tax_id(tax_id) if present(tax_id) else "",
        normalize_iban(iban) if present(iban) else "",
        normalize_name(name) if present(name) else "",
    )


def _key(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", header.lower())


def _pick(row: dict, exact: list[str], contains: list[str] = ()) -> str:
    keyed = {_key(k): (v or "") for k, v in row.items() if k}
    for name in exact:
        if name in keyed:
            return keyed[name]
    for k, v in keyed.items():
        if any(c in k for c in contains):
            return v
    return ""


def load_master(path=None) -> list[dict]:
    path = Path(path or MASTER_PATH)
    if path in _cache:
        return _cache[path]
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            rows.append({
                "vendor_id": _pick(row, ["vendorid", "id"], ["vendorid"]).strip(),
                "legal_name": _pick(row, ["legalname", "name"], ["legal"]).strip(),
                "trade_name": _pick(row, ["tradename"], ["trade"]).strip(),
                "tax_id": normalize_tax_id(_pick(row, ["taxid", "taxnumber"], ["tax"])),
                "iban": normalize_iban(_pick(row, ["iban"], ["iban"])),
                "status": _pick(row, ["status"], ["status"]).strip().lower(),
            })
    _cache[path] = rows
    return rows


def lookup_vendor(tax_id=None, iban=None, name=None, master_path=None) -> list[dict]:
    """Return EVERY matching vendor, with the reason(s) it matched."""
    t, i, _ = norm_args(tax_id, iban, name)
    matches = []
    for v in load_master(master_path):
        matched_on = []
        if t and v["tax_id"] == t:
            matched_on.append("tax_id")
        if i and v["iban"] == i:
            matched_on.append("iban")
        if present(name) and (names_match(name, v["legal_name"]) or
                              (v["trade_name"] and names_match(name, v["trade_name"]))):
            matched_on.append("name")
        if matched_on:
            matches.append({
                "vendor_id": v["vendor_id"], "legal_name": v["legal_name"],
                "status": v["status"], "tax_id": v["tax_id"], "matched_on": matched_on,
            })
    return matches
