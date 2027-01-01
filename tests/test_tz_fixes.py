"""Regressions from the 01.01.2027 defect list, synthetic data only."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))

from invoice_import import quick, storage, sync, validate

OWN, SELLER = "5260250274", "7740001454"


def fields(**extra):
    return dict(dict(seller=SELLER, buyer=OWN, number="FS 1/2027", issue="2027-01-02", kind="invoice",
                     net="1400.00", vat="322.00", gross="1722.00"), **extra)


def record(digest="b"*64, **extra):
    return dict(dict(digest=digest, seller_nip=SELLER, issued="2027-01-02", number="FS 1/2027",
                     batch_id=None, ksef=None, gross="1722.00"), **extra)


def session(register, f=None):
    row = dict(digest="a"*64, output="x.pdf", source=[], checked=True, decision="", reason="",
               fields=f or fields(), sync=dict(firm="f", revision=0, dirty=True))
    s = SimpleNamespace(rows=[row], events=[], owner=OWN, year="2027", register=register,
                        history_keys=set(), scope=dict(selected=True), matches={}, actor="t")
    s.data = lambda i: b""
    s.persist = lambda rows, events: setattr(s, "rows", rows)
    return s


class Server:
    def __init__(self, stored):
        self.stored = stored
        self.saves = 0

    def scoped(self, *a, **k):
        return []

    def invoice(self, firm, digest):
        return self.stored if self.stored and digest == self.stored["digest"] else None

    def find(self, firm, f):
        return self.stored

    def save_invoice(self, *a):
        self.saves += 1
        return dict(revision=1)


FIRM = dict(id="f", nip=OWN, year=2027)


def stored(**extra):
    return dict(digest="b"*64, revision=1, batch_id=None,
                fields=dict(fields=fields(**extra), checked=True, reason="", decision=""))


class Fixes(unittest.TestCase):
    def test_saved_record_stays_registered(self):  # 1-3
        s = session([])
        sync.synchronize(s, Server(None), FIRM, only=0)
        s.matches = quick.match_rows(s, s.register)
        self.assertEqual(s.matches[0], "registered")
        self.assertFalse(storage.needs_review(s, 0))

    def test_same_invoice_other_file(self):  # 4
        s, server = session([]), Server(stored())
        counts = sync.synchronize(s, server, FIRM, only=0)
        self.assertEqual((counts["exists"], counts["conflict"], server.saves), (1, 0, 0))
        self.assertEqual(s.rows[0]["sync"]["digest"], "b"*64)

    def test_conflict_and_load(self):  # 4-5
        server = Server(stored(gross="1000.00"))
        s = session([])
        self.assertEqual(sync.synchronize(s, server, FIRM, only=0)["conflict"], 1)
        self.assertEqual(quick.match_rows(s, s.register)[0], "version_conflict")
        sync.synchronize(s, server, FIRM, only=0, discard=True)
        self.assertEqual(s.rows[0]["fields"]["gross"], "1000.00")

    def test_quantity(self):  # 6-7
        f = dict(items=[dict(quantity="1", unitPrice="70.00", net="1400.00", vat="322.00", gross="1722.00")])
        self.assertFalse(validate.fix_quantities(f))
        self.assertEqual(f["items"][0]["quantity"], "20")
        self.assertEqual(validate.line_amounts("20", "70", "23"), ("1400.00", "322.00", "1722.00"))
        bad = dict(items=[dict(quantity="1", unitPrice="70.00", net="1401.00", gross="1723.23")])
        self.assertTrue(validate.fix_quantities(bad))


class Receipts(unittest.TestCase):
    def test_breakdown_and_date(self):
        from invoice_import import intake
        f = dict(gross="600.00", items=[dict(gross=g) for g in ("132.42","68.05","64.37","105.57","52.17","53.40",
                 "308.19","218.30","89.89","48.71","48.71","5.11","5.11")])
        validate.drop_breakdown(f)
        self.assertEqual([x["gross"] for x in f["items"]], ["132.42","105.57","308.19","48.71","5.11"])
        self.assertEqual(intake.issue_iso("31 жовт. 2026 р., 20:08"), "2026-10-31")


if __name__ == "__main__":
    unittest.main()
