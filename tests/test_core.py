"""Synthetic regression cases adapted from F2 sorter, review and postings."""
import unittest
from copy import deepcopy

from invoice_import import chart, check_balance, groups, inspect_invoice
from invoice_import.domain import nip


def synthetic(n):
    digits = f"0000000{n:02}"
    return digits + str((6*(n//10)+7*(n%10)) % 11)


A, B, C = map(synthetic, (1, 2, 4))


def invoice(seller=B, buyer=A, **changes):
    row = dict(kind="invoice", seller=dict(role="seller", nip=seller),
               buyer=dict(role="buyer", nip=buyer), number="01/F-2",
               dates=dict(issue="2026-03-01"), currency="PLN", net="10", vat="2.30",
               gross="12.30", pages=[1], regions=[[0, 0, 1, 1]])
    if isinstance(seller, dict):
        row["seller"] = seller
    if isinstance(buyer, dict):
        row["buyer"] = buyer
    item = dict(rate="23", net="10", vat="2.30", gross="12.30")
    row.update(items=[item], vatGroups=[item.copy()])
    row.update(changes)
    return row



def inspect(doc, **kw):
    return inspect_invoice(dict(nip=A, name="Alpha"), doc, "2026", **kw)


class Core(unittest.TestCase):
    def test_nip(self):
        self.assertEqual(nip("pl " + A[:3] + "-" + A[3:]), A)
        for value in (None, "0"*10, A[:-1]+"0", "123"):
            with self.assertRaises(ValueError):
                nip(value)

    def test_roles(self):
        for row, expected in [
            (invoice(), "purchase"), (invoice(A, B), "sale"),
            (invoice(A, dict(role="buyer", personName="Test")), "sale"),
            (invoice(B, C, note=A, ksefId=A), "foreign_firm"),
            (invoice(A, A), "review"), (invoice(A[:-1]+"0", B), "review"),
            (invoice(dict(role="payer", nip=A), B), "review"),
            (invoice(dict(role="seller", nip=B, ambiguous=True)), "review"),
            (invoice(dict(role="seller", nip=A, name="Beta"), B), "review"),
            (invoice(evidenceByField={"buyer": [{"conflicts": ["page2"]}]}), "review"),
            (invoice(kind="qr"), "attachment")]:
            with self.subTest(row=row):
                direction, issues = inspect(row)
                if expected in ("sale", "purchase"):
                    self.assertEqual((direction, issues), (expected, []))
                else:
                    self.assertTrue(issues)
                    if expected == "foreign_firm":
                        self.assertIn(expected, issues)

    def test_year(self):
        for day in ("2026-01-01", "2026-12-31"):
            self.assertEqual(inspect(invoice(dates=dict(issue=day)))[1], [])
        doc = invoice(dates=dict(issue="2027-01-01"))
        self.assertIn("outside_year", inspect(doc)[1])
        self.assertFalse(inspect(doc, start="2026-07-01", end="2027-06-30")[1])

    def test_invalid_date(self):
        for day in ("2026-02-29", "20260101", None):
            self.assertIn("invalid_issue", inspect(invoice(dates=dict(issue=day)))[1])

    def test_unsupported(self):
        for changes in (dict(currency="EUR"), dict(reverseCharge=True),
                        dict(kind="correction"), dict(number=" ")):
            self.assertTrue(inspect(invoice(**changes))[1])

    def test_exact_breakdown(self):
        rows = [dict(rate="23", net="100", vat="23", gross="123"),
                dict(rate="8", net="50", vat="4", gross="54")]
        doc = invoice(net="150", vat="27", gross="177", items=rows, vatGroups=rows)
        self.assertEqual(inspect(doc)[1], [])
        for change in (dict(gross="177.01"), dict(net=150), dict(vat=None),
                       dict(vatGroups=[dict(rows[0], currency="EUR"), rows[1]]),
                       dict(vatGroups=[dict(rows[0], rate="8"), rows[1]])):
            self.assertIn("amounts", inspect(dict(doc, **change))[1])


    def test_twenty_lines_one_group(self):
        group = dict(rate="23", net="200", vat="46", gross="246")
        doc = invoice(net="200", vat="46", gross="246", items=invoice()["items"]*20,
                      vatGroups=[group])
        self.assertFalse(inspect(doc)[1])
        doc["vatGroups"] = [invoice()["items"][0]] * 20
        self.assertIn("amounts", inspect(doc)[1])

    def test_rate_identity(self):
        item = dict(rate="0", net="10", gross="10", vat="0")
        for rate in ("ZW", "NP", "0"):
            doc = invoice(gross="10", vat="0", items=[item], vatGroups=[dict(item, rate=rate)])
            self.assertEqual(inspect(doc)[1], [])

    def test_summary_required_but_item_amounts_optional(self):
        for value in ([], None):
            self.assertIn("amounts", inspect(invoice(vatGroups=value))[1])
            self.assertEqual(inspect(invoice(items=value, payable="0", balanceDue="7"))[1], [])

    def test_wrong_tax_even_if_balanced(self):
        row = dict(net="10", vat="2", gross="12")
        item = dict(row, rate="23")
        self.assertIn("amounts", inspect(invoice(**row, items=[item], vatGroups=[item]))[1])

    def test_no_silent_repair(self):
        doc = invoice(gross="12.31")
        original = deepcopy(doc)
        self.assertIn("amounts", inspect(doc)[1])
        self.assertEqual(doc, original)

    def test_rescan_and_history(self):
        rows = [invoice(pages=[4]), invoice(), invoice(number="other")]
        self.assertEqual(list(groups(rows, 1)), [([0], True, "duplicate")])

    def test_conflict(self):
        self.assertEqual(list(groups([invoice(), invoice(net="11")], 2)),
                         [([0, 1], False, "conflicting_sources")])

    def test_partial_chain(self):
        docs = [invoice(number=n) for n in ("1", None, "2")]
        self.assertEqual(list(groups(docs, 3)), [([0, 1, 2], False, "duplicate_candidate")])

    def test_distinct(self):
        for other in (invoice(C), invoice(number="2"), invoice(dates=dict(issue="2025-03-01"))):
            self.assertEqual(list(groups([invoice(), other], 1)), [([0], False, None)])

    def test_balance(self):
        rows = [dict(side="WN", amount="10"), dict(side="WN", amount="2.30"),
                dict(side="MA", amount="12.30")]
        self.assertEqual(str(check_balance(rows, "12.30")["WN"]), "12.30")
        for bad in (rows[:-1], rows+[dict(side="XX", amount="1")], []):
            with self.assertRaises(ValueError):
                check_balance(bad, "12.30")
        with self.assertRaises(ValueError):
            check_balance(rows, "12.31")

    def test_half_cent_and_precision(self):
        for net, vat, gross, ok in [
            ("0.50", "0.12", "0.62", True),
            ("0.50", "0.11", "0.61", False),
            ("0.50", "0.115", "0.615", False),
        ]:
            row = dict(net=net, vat=vat, gross=gross)
            item = dict(row, rate="23")
            doc = invoice(**row, items=[item], vatGroups=[item])
            self.assertEqual(inspect(doc)[1], [] if ok else ["amounts"])

    def test_summary_overrides_line_rounding(self):
        item = dict(rate="23", net="0.50", vat="0.12", gross="0.62")
        group = dict(rate="23", net="1", vat="0.23", gross="1.23")
        doc = invoice(net="1", vat="0.23", gross="1.23", items=[item]*2, vatGroups=[group])
        self.assertEqual(inspect(doc)[1], [])


TAX = "0000000017"
OTHER = "0000000023"
YEAR = "2026"


def page(tax=TAX, year=YEAR, net="001", company="Demo"):
    head = f"Plan kont\nROK: {year}\n{company}\nNIP: {tax}"
    def row(level, code, name):
        return [(chart.INDENTS[level], code), (110, "Abbr"), (321, name), (715, "Type")]
    rows = [row(0, net, "Income"), row(1, "02", "Detail"), row(2, "3", "Goods"),
            row(0, "004", "Other"), row(0, "005", "VAT"), row(0, "006", "Settlement"),
            [(90, "Partners"), (715, "kartoteka")]]
    return head, rows


def fake_page(**kwargs):
    head, rows = page(**kwargs)
    return head + "\n" + "\n".join(" ".join(w for _, w in row) for row in rows), rows


class PlanTests(unittest.TestCase):
    def parse(self, *pages):
        return chart.parse(pages, dict(nip=TAX, firmId="demo"), YEAR)

    def test_indents(self):
        rows = self.parse(fake_page())["accounts"]
        self.assertEqual(rows[2]["parent"], "001-02")
        self.assertEqual(rows[-1]["directory"], "Partners")

    def test_reject(self):
        for other in (fake_page(tax=OTHER), fake_page(year="2025"), fake_page(company="B"),
                      fake_page(), ("", [])):
            with self.assertRaises(ValueError):
                self.parse(fake_page(), other)
