"""Synthetic OCR and VAT controls for 1.1.2."""
from decimal import Decimal
from invoice_import.intake import issue_iso
from invoice_import.validate import vat_matches

assert issue_iso("7 lipca 2026") == "2026-07-07"
try:
    issue_iso("31 lutego 2026")
except ValueError:
    pass
else:
    raise AssertionError("invalid date")
assert vat_matches(map(Decimal, ("100", "23", "123")), "23")
assert vat_matches(map(Decimal, ("100.02", "23.01", "123.03")), "23")
assert not vat_matches(map(Decimal, ("100", "23.01", "123.01")), "23")
print("5 checks OK")
