import unittest
from copy import deepcopy

from invoice_import.rules import propose
from test_core import A, B, C, invoice


def item(net, vat, gross, rate="23", category="rent"):
    return dict(net=str(net), vat=str(vat), gross=str(gross), rate=rate, category=category)


class Rules(unittest.TestCase):
    def setUp(self):
        self.owner = dict(firmId="x", nip=A)
        self.doc = invoice()
        self.doc["items"][0]["category"] = "rent"
        address = dict(name="Test", street="Street", house="2", postalCode="00-000", city="Town")
        self.doc["seller"].update(address)
        self.card = dict(address, nip=B, fk=42)
        self.plan = dict(self.owner, year="2026", accounts=[
            dict(code=c, postingAllowed=True) for c in
            ("401", "402", "701", "840", "221", "222", "201-3-1", "202-3-1")])
        self.rules = {key: dict(basis="net", categories={"rent": [account], "power": ["402"]},
                                vat=vat, settlement=base) for key, account, vat, base in
                      [("purchase", "401", "221", "202-3-1"), ("sale", "701", "222", "201-3-1"),
                       ("advance", "840", "222", "201-3-1")]}

    def proposal(self, year="2026", history=(), **kw):
        return propose(self.owner, self.doc, year, self.plan, self.rules, self.card,
                       history=history, **kw)

    def blocked(self, issue, **kw):
        result = self.proposal(**kw)
        self.assertIn(issue, result["issues"])
        self.assertEqual((result["status"], result["postings"]), ("review", []))

    def sale(self):
        self.doc["buyer"] = dict(self.doc["seller"], role="buyer")
        self.doc["seller"] = dict(role="seller", nip=A)

    def test_twenty(self):
        self.doc.update(net="200", vat="46", gross="246", items=self.doc["items"]*20,
                        vatGroups=[item(200, 46, 246)])
        before = deepcopy(self.doc)
        result = self.proposal()
        self.assertEqual(result["vatGroups"], [dict(rate="23", net="200.00", vat="46.00", gross="246.00")])
        self.assertEqual(self.doc, before)

    def test_categories_and_rates(self):
        first, second = item(500, 115, 615), item(1000, 80, 1080, "8", "power")
        self.doc.update(net="2500", vat="425", gross="2925", items=[first]*3+[second],
                        vatGroups=[item(1500, 345, 1845), second])
        result = self.proposal()
        self.assertEqual(len(result["vatGroups"]), 2)
        self.assertEqual([r["account"] for r in result["postings"]], ["401", "221", "202-3-1-42"])
        self.doc["vatGroups"].pop()
        self.blocked("amounts")

    def test_postings_use_printed_summary(self):
        self.doc["items"] = [dict(category="rent", quantity="3", unitPrice="1", vat="")]
        self.doc["vatGroups"][0]["rate"] = "23% lub 22%"
        self.doc.update(payable="0", balanceDue="99")
        result = self.proposal()
        self.assertEqual(result["vatGroups"], [dict(rate="23",net="10.00",vat="2.30",gross="12.30")])
        self.assertEqual([p["amount"] for p in result["postings"]], ["10.00","2.30","12.30"])

    def test_manual(self):
        split = [dict(account="401", amount="3"), dict(account="402", amount="7")]
        result = self.proposal(split=split)
        self.assertEqual(result["vatGroups"], self.proposal()["vatGroups"])
        self.assertEqual([r["amount"] for r in result["postings"]], ["3.00", "7.00", "2.30", "12.30"])
        self.blocked("split_total", split=split[:1])
        self.blocked("missing_account", split=[dict(account="999", amount="10")])

    def test_tie(self):
        self.doc["items"] = [item(5, "1.15", "6.15", category=k) for k in ("rent", "power")]
        self.blocked("category_tie")
        self.rules["purchase"].pop("basis")
        self.blocked("category_basis")

    def test_accounts(self):
        self.plan["accounts"][0]["postingAllowed"] = None
        self.blocked("unconfirmed_account")
        self.rules["purchase"]["categories"]["rent"].append("402")
        self.blocked("ambiguous_account")

    def test_advance(self):
        self.doc["kind"] = "advance"
        self.assertEqual(self.proposal()["direction"],"purchase")
        self.assertEqual(self.proposal()["postings"][0]["account"],"401")
        self.rules["advance_purchase"]=dict(self.rules["purchase"],categories={"rent":["402"]})
        self.assertEqual(self.proposal()["postings"][0]["account"],"402")
        self.sale()
        result = self.proposal()
        self.assertEqual(result["direction"], "sale")
        self.assertEqual([(r["side"], r["account"]) for r in result["postings"]],
                         [("MA", "840"), ("MA", "222"), ("WN", "201-3-1-42")])
        self.doc["kind"] = "invoice"
        self.assertEqual(self.proposal()["postings"][0]["account"], "701")

    def test_year(self):
        self.doc["dates"]["issue"] = "2027-01-01"
        self.blocked("outside_year")
        self.blocked("wrong_plan", year="2027")
        self.plan["year"] = "2027"
        self.assertEqual(self.proposal(year="2027")["status"], "draft")

    def test_foreign(self):
        self.doc["buyer"]["nip"] = C
        self.blocked("foreign_firm")

    def test_card(self):
        self.card["city"] = "Other"
        self.blocked("card_conflict")
        self.card.pop("city")
        self.blocked("incomplete_card")

    def test_duplicate(self):
        self.blocked("duplicate", history=[deepcopy(self.doc)])
        self.blocked("missing_history", history=None)
        self.doc["digest"] = "a"*64
        self.blocked("conflicting_sources", history=[dict(self.doc, number="other")])

    def test_exceptions(self):
        self.doc["issues"] = ["missing_page"]
        self.blocked("source_review")
        self.doc.update(kind="correction", issues=[])
        self.blocked("unsupported_kind")

    def test_rounding(self):
        self.doc.update(net="0.06", vat="0.02", gross="0.08",
                        items=[item("0.03", "0.01", "0.04")]*2,
                        vatGroups=[item("0.06", "0.02", "0.08")])
        self.blocked("amounts")

    def test_registry_key(self):
        prior = dict(self.doc, number=" 01/f-2 ")
        self.blocked("duplicate", history=[prior])
        prior["buyer"] = dict(role="buyer", nip=C)
        self.blocked("conflicting_sources", history=[prior])

    def test_exempt(self):
        row = item(10, 0, 10, "ZW")
        self.doc.update(items=[row], vatGroups=[row], vat="0", gross="10")
        self.assertEqual(len(self.proposal()["postings"]), 2)
        self.blocked("vat_account_conflict", split=[dict(account="221", amount="10")])

    def test_advance_reservation(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from invoice_import import registry
        self.sale()
        self.doc["kind"] = "advance"
        with TemporaryDirectory() as folder:
            db = Path(folder) / "test.sqlite"
            registry.create(db, "root", [A])
            registry.snapshot(db, "root", A, [], confirmed=True)
            args = db, "root", A, self.doc, "2026"
            self.assertTrue(registry.reserve(*args, "a"*64)[2])
            self.assertFalse(registry.reserve(*args, "b"*64)[2])
            self.doc["kind"] = "invoice"
            with self.assertRaises(ValueError):
                registry.reserve(*args, "c"*64)
