import unittest

from invoice_import.checks import inspect_invoice
from invoice_import.trade import signals
from test_core import A, B, invoice


class Trade(unittest.TestCase):
    def setUp(self):
        self.doc = invoice(seller=dict(role="seller", country="US", vatId="US001"),
                           tradeRead=True, foreignVat="no", reverseCharge="no")
        self.doc["buyer"]["country"] = "PL"
        self.doc["items"][0]["supply"] = "service"

    def test_import_pln(self):
        direction, issues = inspect_invoice({"nip": A}, self.doc, "2026")
        self.assertEqual(direction, "purchase")
        self.assertIn("service_import_other", issues)
        self.assertIn("tax_review", issues)

    def test_no_inference_from_currency(self):
        doc = invoice(currency="EUR",vat="0",gross="10")
        self.assertEqual(signals(doc,"purchase"),["foreign_currency"])
        self.assertEqual(signals(invoice(),"purchase"),[])

    def test_exceptions(self):
        for changes, expected in ((dict(exception="Hotel"),"special_service"),
                                  (dict(foreignVat="yes"),"foreignVat_review"),
                                  (dict(items=[]),"unknown_supply"),
                                  (dict(items=[dict(supply="goods")]),"foreign_goods"),
                                  (dict(items=[dict(supply="goods"),dict(supply="service")]),"mixed_supply"),
                                  (dict(seller=dict(country="FR",vatId="DE001")),"country_conflict"),
                                  (dict(seller=dict(country="ZZ",vatId="ZZ001")),"country_unknown")):
            flags = signals(dict(self.doc,**changes),"purchase")
            self.assertIn(expected, flags)
            self.assertFalse(any(k.startswith("service_import") for k in flags))

    def test_sale(self):
        self.doc["buyer"],self.doc["seller"] = self.doc["seller"],self.doc["buyer"]
        for role in ("seller","buyer"):
            self.doc[role]["role"] = role
        direction, issues = inspect_invoice({"nip": A}, self.doc, "2026")
        self.assertEqual(direction,"sale")
        self.assertIn("foreign_party",issues)
        self.assertNotIn("service_import_other",issues)

    def test_domestic_flags(self):
        self.doc["seller"] = dict(country="PL",nip=B,vatId="PL"+B)
        self.assertEqual(signals(self.doc,"purchase"),[])
        self.doc["reverseCharge"] = "yes"
        self.assertEqual(signals(self.doc,"purchase"),["reverseCharge_review"])
        self.doc["seller"]["vatId"] = "PL"+A
        self.assertIn("country_conflict",signals(self.doc,"purchase"))
