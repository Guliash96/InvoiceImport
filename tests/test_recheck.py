import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from invoice_import import gemini, intake, recheck
from test_core import A, B
from test_intake import packet, sample


def response(row):
    return {"usageMetadata": {"promptTokenCount": 100, "totalTokenCount": 120},
            "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(row)}]}}]}


class Retry(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name)/"test.sqlite"
        self.first = dict(number="123", seller=B, buyer=A, issue="2026-03-07",
                          net="100.00", vat="23.00", gross="123.00", currency="PLN")
        self.doc = intake.pdf.open(stream=packet([sample("123")]), filetype="pdf")
        self.addCleanup(self.doc.close)

    def test_printed_issue(self):
        for printed in ("2026.03.01","01.03.2026","01-03-2026","2026/03/01"):
            text = "Data wystawienia:    " + printed + "\nData dostawy: 2026.02.28"
            self.assertEqual(intake.fields(text)["issue"], "2026-03-01")
            self.assertEqual(recheck.normalized("issue",printed), "2026-03-01")
        for bad in ("31.02.2026","2026.02-28","02.03.04"):
            with self.assertRaises(ValueError):
                intake.issue_iso(bad)
        self.assertNotIn("issue",intake.fields("Data wystawienia:\nData dostawy: 2026.02.28"))

    def test_issue_label_and_payment_deadline(self):
        title = "Data wystawienia, z zastrzeżeniem art. 106na ust. 1 ustawy: "
        due = "Termin płatności: 18.03.2026"
        self.assertEqual(intake.fields(title + "01.03.2026 " + due)["issue"], "2026-03-01")
        self.assertNotIn("issue", intake.fields(title + "\n" + due))
        self.assertIn("multiple_issue", intake.fields(title + "01.03.2026 18.03.2026")["issues"])

    def test_details_issue_guard(self):
        import sqlite3
        from contextlib import closing
        wire = dict(self.first, **dict.fromkeys(gemini.TRADE,""),items=[],vatGroups=[])
        for role in ("seller","buyer"):
            wire[role+"Nip"] = wire.pop(role)
        data = packet([sample("123")])
        for printed, status in (("01.03.2026","ok"), ("2026.03.07","review"), ("","ok")):
            result = gemini.benchmark(self.db,"details_pdf",data,
                                      send=lambda _: response(dict(wire,issue=printed)))
            self.assertEqual(result["status"],status)
            self.assertEqual(result["issueCheck"]["local"],["2026-03-01"])
            self.assertEqual(result["issueCheck"]["ocrOnly"], not printed)
            self.assertEqual(result["fields"]["issue"],"2026-03-01" if status=="ok" else "2026-03-07")
            self.assertEqual(result["fields"]["number"],"123")
            with closing(sqlite3.connect(self.db)) as db:
                saved = db.execute("SELECT status,result FROM attempts WHERE id=?",(result["id"],)).fetchone()
                self.assertEqual((saved[0],json.loads(saved[1])),(status,result["fields"]))

    def test_ambiguous_issue(self):
        data = packet([sample("123"),sample("123")])
        for other in ({"issue":"2026-03-02","issues":[]},{"issues":["multiple_issue"]}):
            with patch.object(intake,"fields",side_effect=[{"issue":"2026-03-01","issues":[]},other]):
                result = recheck.check_issue(data,dict(status="ok",fields={"issue":""}))
                self.assertEqual(result["status"],"review")
                self.assertFalse(result["issueCheck"]["ocrOnly"])
                self.assertEqual(result["fields"]["issue"],"")

    def test_auto_and_cache(self):
        calls = []

        def send(payload):
            calls.append(payload)
            if len(calls) == 1:
                return response(self.first)
            prompt = payload["contents"][0]["parts"][0]["text"]
            self.assertNotIn("2026", prompt)
            return response({"issue": "2026-03-01"})

        png = intake.image(self.doc[0], 110)
        for _ in range(2):
            result = gemini.benchmark(self.db, "scan", png, send=(
                send if not calls else lambda p: response(self.first) if
                len(p["generationConfig"]["responseSchema"]["required"]) > 1 else self.fail("duplicate")))
            self.assertEqual(result["fields"]["issue"], "2026-03-01", result)
            self.assertEqual(result["comparison"]["original"], self.first)
            self.assertEqual(result["comparison"]["evidence"]["issue"]["status"], "confirmed")
        self.assertEqual(len(calls), 2)
        self.assertEqual(result["micro_usd"], 300)

    def test_unconfirmed(self):
        def timeout(payload):
            raise TimeoutError
        for i, send in enumerate((lambda p: response({"issue": "2026-03-07"}),
                                  lambda p: response({"issue": "bad"}), timeout)):
            result = recheck.verify_page(self.db.with_name(str(i)), self.doc[0], self.first, send=send)
            self.assertIn("issue", result["review"])
            self.assertEqual(result["fields"], self.first)

    def test_ambiguous_dates(self):
        words = "dnia 19.05.2025 dnia 20.05.2025".split()
        tsv = "\n".join(f"5\t1\t1\t1\t{i//2}\t1\t15\t10\t30\t12\t90\t{w}" for i,w in enumerate(words))
        with patch.object(intake, "tesseract", return_value=tsv):
            result = recheck.verify_page(self.db, self.doc[0], self.first, send=self.fail)
        self.assertIn("issue", result["review"])
        self.assertFalse(self.db.exists())

    def test_balance_and_budget(self):
        changed = dict(self.first, issue="2026-03-01", gross="124.00", net="101.00")
        with patch.object(recheck, "locate", return_value={"gross": [(recheck.amount("123"), (20, 20, 80, 60))]}):
            with patch.object(intake, "tesseract", return_value=""):
                with patch.object(gemini, "LIMIT", 0):
                    result = recheck.verify_page(self.db, self.doc[0], changed, send=self.fail)
                    self.assertIn("gross", result["review"])
                result = recheck.verify_page(self.db, self.doc[0], changed,
                                             send=lambda p: response({"gross": "123"}))
                self.assertEqual(result["fields"], changed)
                self.assertIn("inconsistent_result", result["review"])
