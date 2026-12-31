import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6 import QtWidgets as W
from invoice_import import intake, quick, recheck, shared, sync
from invoice_import.demo import Demo
from invoice_import.window import Window
from test_core import A, B, C
from test_intake import packet, sample


class WorkflowFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.api = Demo()
        self.firm = dict(self.api.firm, nip=A)
        self.api.firm = self.firm
        self.api.sources = lambda f: (dict(year="2026", nip=f["nip"], accounts=self.api.data["accounts"]), {})
        self.api.scoped = lambda *args: []
        self.api.invoice = lambda *args: None
        self.api.email = "test@example.invalid"
        self.api.workspace_rpc = lambda *args, **kw: {}
        self.api.profile = dict(
            budget=dict(percent=10, remaining=1000000, orgLeft=1000000, orgLimit=25000000),
            retries=2,
        )
        self.api.save_invoice = Mock(return_value=dict(revision=1))
        self.api.events = Mock()

    def _clean_fields(self, seller=B, buyer=A, number="FV/1/2026", buyer_name=""):
        line = dict(rate="23", net="100.00", vat="23.00", gross="123.00")
        return dict(
            kind="invoice", number=number, issue="2026-03-01",
            seller=seller, buyer=buyer, buyerName=buyer_name,
            net="100.00", vat="23.00", gross="123.00", currency="PLN",
            sellerCountry="PL", buyerCountry="PL", sellerVatId="", buyerVatId="",
            reverseCharge="no", foreignVat="no", exception="",
            items=[dict(line, description="Usługa", supply="service", quantity="1", unit="szt", unitPrice="100.00", category="services")],
            vatGroups=[line], ocrReview=[],
        )

    def test_due_optional_but_invalid_rejected(self):
        row = self.api.data["rows"][0]
        card = self.api.data["cards"][0]
        firm = dict(self.api.firm, nip="0000000017")
        base = dict(
            party=card["id"], card=shared.address(card), payment="transfer", confirmed=True,
            operation="2026-12-10", received="2026-12-10", vatAccount="221-2",
            split=[dict(account="403-10", amount="1600.00")],
        )
        ok = shared.approval(firm, self.api.data["accounts"], self.api.data["cards"], row, dict(base, due=""))
        self.assertEqual(ok["postings"][-1]["amount"], "1968.00")
        rec = shared.record(firm, self.api.data["accounts"], self.api.data["cards"], row, dict(base, due=None))
        self.assertEqual(rec["doc"]["dates"]["due"], "2026-12-10")
        with self.assertRaisesRegex(ValueError, "invalid_date"):
            shared.record(firm, self.api.data["accounts"], self.api.data["cards"], row, dict(base, due="00"))

    def test_person_buyer_not_flagged_in_ocr_review(self):
        data = packet([f"Faktura nr: FV/1\nSprzedawca NIP: {A}\nNabywca: Jan Testowy\nData wystawienia: 2026-03-01\nNetto: 100.00\nVAT 23%: 23.00\nBrutto: 123.00"])
        result = dict(status="ok", fields=self._clean_fields(seller=A, buyer="", buyer_name="Jan Testowy"))
        with patch.object(intake, "tesseract", return_value="5\t1\t1\t1\t1\t1\t10\t10\t20\t10\t99\tData\n5\t1\t1\t1\t1\t2\t40\t10\t20\t10\t99\twystawienia:\n5\t1\t1\t1\t1\t3\t80\t10\t20\t10\t99\t2026-03-01"):
            checked = recheck.check_issue(data, result)
        self.assertNotIn("buyer", checked["fields"]["ocrReview"])

    def test_auto_accept_and_sync_clean_vs_anomaly(self):
        src = self.root / "in"
        src.mkdir()
        pdf_path = src / "mix.pdf"
        pdf_path.write_bytes(packet([sample("CLEAN/1"), sample("BAD/2")]))
        s = quick.prepare([pdf_path], self.api, self.firm, "Tester", root=self.root / "work")
        self.addCleanup(s.lock.unlock)
        clean = dict(status="ok", fields=self._clean_fields(number="CLEAN/1"), issueCheck=dict(confirmed=True))
        anomaly = dict(status="review", fields=dict(self._clean_fields(number="BAD/2"), ocrReview=["gross"]), issueCheck=dict(confirmed=False))
        with patch.object(s, "recognize", side_effect=[clean, anomaly]):
            done, status = quick.recognize(s, [0, 1], auto_sync=True)
        self.assertEqual((done, status), (2, "ok"))
        self.assertTrue(s.rows[0]["checked"])
        self.assertFalse(s.rows[1]["checked"])
        self.assertEqual(s.last_run["saved"], 1)
        self.assertEqual(s.last_run["anomalies"], 1)
        self.api.save_invoice.assert_called_once()

    def test_local_reason_and_hidden_foreign(self):
        src = self.root / "in"
        src.mkdir()
        pdf_path = src / "foreign.pdf"
        pdf_path.write_bytes(packet([sample("OWN/1"), sample("OTHER/1", seller=B, buyer=C)]))
        s = quick.prepare([pdf_path], self.api, self.firm, "Tester", root=self.root / "work")
        self.addCleanup(s.lock.unlock)
        self.assertEqual(sync.local_reason(s, self.firm, 0), "not_checked")
        self.assertEqual(sync.local_reason(s, self.firm, 1), "foreign_firm")
        win = Window("UA")
        self.addCleanup(win.close)
        win.session = s
        win.filter.setCurrentIndex(1)
        win.refresh()
        self.assertEqual(win.visible, [0])
        self.assertFalse(win.foreign_button.isHidden())
        win.toggle_foreign()
        self.assertEqual(win.visible, [0, 1])

    def test_manual_recognize_no_checkbox_required(self):
        src = self.root / "in"
        src.mkdir()
        pdf_path = src / "one.pdf"
        pdf_path.write_bytes(packet([sample("ONE/1")]))
        s = quick.prepare([pdf_path], self.api, self.firm, "Tester", root=self.root / "work")
        self.addCleanup(s.lock.unlock)
        win = Window("UA")
        self.addCleanup(win.close)
        win.cloud = self.api, self.firm
        win.session = s
        win.filter.setCurrentIndex(1)
        win.refresh()
        win.check.setChecked(False)
        with patch.object(W.QMessageBox, "question", return_value=W.QMessageBox.Yes), \
             patch.object(win, "run") as run, patch.object(win, "warn") as warn:
            win.recognize()
            warn.assert_not_called()
            run.assert_called_once()



    def test_fakturowo_layout_and_local_match(self):
        parsed = intake.fields("Data wystawienia\n27-11-2026\nData sprzedaży\n27-11-2026\nFaktura VAT 38/11/2026")
        self.assertEqual(parsed["issue"], "2026-11-27")
        self.assertEqual(parsed["number"], "38/11/2026")
        corr = intake.fields("Faktura korygująca FK/1/11/2026\nData wystawienia\n03-11-2026")
        cont = intake.fields("Przyczyna korekty: Korekta daty sprzedaży\nPodpis")
        self.assertEqual(intake.split([corr, cont]), [[1, 2]])
        src = self.root / "in"
        src.mkdir()
        pdf_path = src / "local.pdf"
        pdf_path.write_bytes(packet([sample("LOC/1")]))
        s = quick.prepare([pdf_path], self.api, self.firm, "Tester", root=self.root / "work")
        self.addCleanup(s.lock.unlock)
        s.matches[0] = "local_match"
        clean = dict(status="ok", fields=self._clean_fields(number="LOC/1"), issueCheck=dict(confirmed=True))
        ok, reasons = quick.can_auto_accept(s, 0, clean["fields"], issue_check=clean["issueCheck"], matches=s.matches)
        self.assertTrue(ok, reasons)
        with patch.object(s, "recognize", return_value=clean):
            done, status = quick.recognize(s, [0], auto_sync=True)
        self.assertEqual((done, status), (1, "ok"))
        self.assertEqual(s.last_run["saved"], 1)



    def test_multiline_issue_confirmed(self):
        data = packet([f"Data wystawienia\n26-11-2026\nData sprzedaży\n26-11-2026\nFaktura VAT 34/11/2026"])
        fields = dict(self._clean_fields(seller=A, buyer="", buyer_name="Jan Testowy", number="34/11/2026"), issue="2026-11-26")
        tsv = (
            "5\t1\t1\t1\t1\t1\t10\t10\t30\t10\t99\tData\n"
            "5\t1\t1\t1\t1\t2\t45\t10\t60\t10\t99\twystawienia\n"
            "5\t1\t1\t1\t2\t1\t10\t25\t60\t10\t99\t26-11-2026"
        )
        with patch.object(intake, "tesseract", return_value=tsv):
            checked = recheck.check_issue(data, dict(status="ok", fields=fields))
        self.assertEqual(checked["status"], "ok")
        self.assertTrue(checked["issueCheck"]["confirmed"])
        self.assertEqual(checked["fields"]["ocrReview"], [])



    def test_rate_percent_stripped(self):
        from invoice_import import gemini
        line = dict(rate="23%", net="2500.00", vat="575.00", gross="3075.00")
        item = dict(line, description="Usługa", supply="service", quantity="1", unit="szt", unitPrice="2500.00", category="services")
        row = dict(fields=dict(kind="invoice", number="29/11/2026", issue="2026-11-24", seller=A, buyer="", buyerName="Jan Testowy",
                               net="2500.00", vat="575.00", gross="3075.00", currency="PLN",
                               sellerCountry="PL", buyerCountry="PL", reverseCharge="no", foreignVat="no",
                               items=[item], vatGroups=[line]))
        merged = quick.merge(dict(fields={}), dict(fields=row["fields"]))
        self.assertEqual(merged["items"][0]["rate"], "23")
        self.assertEqual(merged["vatGroups"][0]["rate"], "23")
        self.assertNotIn("net", merged.get("ocrReview", []))


if __name__ == "__main__":
    unittest.main()
