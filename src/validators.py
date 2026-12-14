"""Rules R1 to R7 as plain functions: values in, reason codes out."""
import re

from schema import REQUIRED_FIELDS

BANK_CODES = {
    "0011": "Delta Commercial Bank",
    "0023": "Nile Capital Bank",
    "0037": "Cairo Trade Bank",
    "0042": "Suez Union Bank",
    "0056": "Alexandria Gulf Bank",
    "0068": "Misr Heritage Bank",
}
CR_OFFICES = [
    "Cairo", "Giza", "Alexandria", "10th of Ramadan", "6th of October", "Obour", "Sadat City",
    "Badr City", "Mansoura", "Tanta", "Zagazig", "Ismailia", "Port Said", "Suez", "Damietta",
    "Fayoum", "Beni Suef", "Minya", "Assiut", "Sohag", "Kafr El Sheikh",
]
FREE_EMAIL_DOMAINS = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com"}

# Arabic-Indic (U+0660..) and Eastern Arabic-Indic (U+06F0..) digits -> 0-9
_DIGITS = {0x0660 + i: str(i) for i in range(10)} | {0x06F0 + i: str(i) for i in range(10)}
_SEPARATORS = re.compile(r"[\s\-\u2010-\u2015]")


def present(value) -> bool:
    return value is not None and str(value).strip() != ""


def to_ascii_digits(value) -> str:
    return str(value).translate(_DIGITS)


def strip_separators(value) -> str:
    return _SEPARATORS.sub("", to_ascii_digits(value))


# ---------- normalizers ----------
def normalize_tax_id(value) -> str:
    return strip_separators(value)


def normalize_iban(value) -> str:
    return strip_separators(value).upper()


def normalize_mobile(value) -> str:
    """Return the local form (01xxxxxxxxx) when a +20 / 0020 prefix is used."""
    s = re.sub(r"[()\.]", "", strip_separators(value))
    if s.startswith("+20"):
        return "0" + s[3:]
    if s.startswith("0020"):
        return "0" + s[4:]
    return s


def format_mobile(value) -> str:
    """+20 followed by 10 digits when valid, otherwise the cleaned text."""
    local = normalize_mobile(value)
    return "+20" + local[1:] if re.fullmatch(r"01[0125]\d{8}", local) else local


def _norm_text(value) -> str:
    return re.sub(r"\s+", " ", str(value).strip()).casefold()


# ---------- rules ----------
def check_required(supplier: dict) -> list[str]:
    return [f"MISSING_FIELD:{f}" for f in REQUIRED_FIELDS if not present(supplier.get(f))]


def check_tax_id(value) -> list[str]:  # R2
    return [] if re.fullmatch(r"\d{9}", normalize_tax_id(value)) else ["TAX_ID_INVALID"]


def check_cr(number, office) -> list[str]:  # R3
    bad = False
    if present(number) and not re.fullmatch(r"\d{4,6}", re.sub(r"\s", "", to_ascii_digits(number))):
        bad = True
    if present(office) and _norm_text(office) not in {_norm_text(o) for o in CR_OFFICES}:
        bad = True
    return ["CR_INVALID"] if bad else []


def iban_is_valid(value) -> bool:  # R4 core
    iban = normalize_iban(value)
    if not re.fullmatch(r"EG\d{27}", iban):
        return False
    moved = iban[4:] + iban[:4]
    number = "".join(str(int(ch, 36)) for ch in moved)  # E -> 14, G -> 16, digits stay
    return int(number) % 97 == 1


def check_iban(value) -> list[str]:  # R4
    return [] if iban_is_valid(value) else ["IBAN_INVALID"]


def check_bank_name(iban, bank_name) -> list[str]:  # R5 (only when R4 passes)
    if not (iban_is_valid(iban) and present(bank_name)):
        return []
    expected = BANK_CODES.get(normalize_iban(iban)[4:8])
    if expected is None or _norm_text(expected) != _norm_text(bank_name):
        return ["BANK_NAME_MISMATCH"]
    return []


def check_mobile(value) -> list[str]:  # R6a
    return [] if re.fullmatch(r"01[0125]\d{8}", normalize_mobile(value)) else ["MOBILE_INVALID"]


def _split_email(value):
    s = str(value).strip()
    if s.count("@") != 1 or re.search(r"\s", s):
        return None
    name, domain = s.split("@")
    if not name or "." not in domain or domain.startswith(".") or domain.endswith("."):
        return None
    return name, domain.lower()


def check_email(value) -> list[str]:  # R6b
    return [] if _split_email(value) else ["EMAIL_INVALID"]


def check_free_email(value) -> list[str]:  # R6c (warning)
    parts = _split_email(value)
    return ["FREE_EMAIL_DOMAIN"] if parts and parts[1] in FREE_EMAIL_DOMAINS else []


def check_category(value) -> list[str]:  # R7
    if not present(value):
        return []
    return [] if value in ("raw_materials", "packaging") else ["OUT_OF_SCOPE_CATEGORY"]
