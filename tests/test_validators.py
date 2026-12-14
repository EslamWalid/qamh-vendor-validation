"""Plain-assert tests. Run: python tests/test_validators.py   (or pytest)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import validators as V  # noqa: E402
from lookup_tool import names_match, normalize_name  # noqa: E402


def test_iban_examples_from_rules():
    assert V.check_iban("EG81 0011 5306 2601 8159 0830 1661 3") == []
    assert V.check_iban("EG90 0011 5306 2601 8159 0830 1661 3") == ["IBAN_INVALID"]


def test_iban_format():
    assert V.check_iban("EG81001153062601815908301661") == ["IBAN_INVALID"]  # too short
    assert V.check_iban("") == ["IBAN_INVALID"]
    assert V.check_iban("eg81-0011-5306-2601-8159-0830-1661-3") == []  # case, dashes


def test_bank_name():
    iban = "EG81 0011 5306 2601 8159 0830 1661 3"  # code 0011 = Delta Commercial Bank
    assert V.check_bank_name(iban, "Delta Commercial Bank") == []
    assert V.check_bank_name(iban, "Cairo Trade Bank") == ["BANK_NAME_MISMATCH"]
    assert V.check_bank_name("EG90 0011 5306 2601 8159 0830 1661 3", "Cairo Trade Bank") == []  # only if R4 passes


def test_tax_id():
    assert V.check_tax_id("123-456-789") == []
    assert V.check_tax_id("123 456 789") == []
    assert V.check_tax_id("١٢٣٤٥٦٧٨٩") == []  # Arabic-Indic digits
    assert V.check_tax_id("12345678") == ["TAX_ID_INVALID"]  # REG-003 case: 8 digits
    assert V.check_tax_id("1234567890") == ["TAX_ID_INVALID"]
    assert V.check_tax_id("12345678A") == ["TAX_ID_INVALID"]


def test_commercial_register():
    assert V.check_cr("12345", "Cairo") == []
    assert V.check_cr("12 345", "10th of Ramadan") == []
    assert V.check_cr("123", "Cairo") == ["CR_INVALID"]
    assert V.check_cr("1234567", "Cairo") == ["CR_INVALID"]
    assert V.check_cr("12345", "Paris") == ["CR_INVALID"]


def test_mobile():
    assert V.check_mobile("01004823391") == []
    assert V.check_mobile("+20 100 482 3391") == []
    assert V.check_mobile("0020-100-482-3391") == []
    assert V.format_mobile("+20 100 482 3391") == "+201004823391"
    assert V.check_mobile("0213456789") == ["MOBILE_INVALID"]  # landline
    assert V.check_mobile("01304823391") == ["MOBILE_INVALID"]  # 013 is not a mobile prefix
    assert V.check_mobile("0100482339") == ["MOBILE_INVALID"]  # 10 digits


def test_email():
    assert V.check_email("sara@example.com.eg") == []
    assert V.check_email("sara@@example.com") == ["EMAIL_INVALID"]
    assert V.check_email("@example.com") == ["EMAIL_INVALID"]
    assert V.check_email("sara@localhost") == ["EMAIL_INVALID"]
    assert V.check_free_email("sara@Gmail.com") == ["FREE_EMAIL_DOMAIN"]
    assert V.check_free_email("sara@example.com") == []


def test_category():
    assert V.check_category("raw_materials") == [] and V.check_category("packaging") == []
    assert V.check_category("other") == ["OUT_OF_SCOPE_CATEGORY"]


def test_required_fields():
    codes = V.check_required({"legal_name": "X S.A.E.", "iban": None, "tax_id": "  "})
    assert "MISSING_FIELD:iban" in codes and "MISSING_FIELD:tax_id" in codes
    assert "MISSING_FIELD:legal_name" not in codes


def test_name_matching():
    assert normalize_name("Al-Nour Trading Co.") == "nour"
    assert names_match("El Nile Flour Mills S.A.E.", "Nile Flour Mills Co.")
    assert not names_match("Nile Flour Mills", "Delta Packaging")


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} test groups passed")
