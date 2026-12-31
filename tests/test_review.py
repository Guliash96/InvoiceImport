import base64
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import pymupdf as pdf
from PySide6 import QtWidgets as W
from invoice_import import intake, registry
from invoice_import.review import Review
from invoice_import.window import Window
from test_core import A,B,C
from test_intake import sample,packet
import test_rules


class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)/"in"
        self.folder.mkdir()
        self.work = self.folder.parent/"work"
        (self.folder/"in.pdf").write_bytes(packet([sample("A",part="1/2"),
                                                  sample("A",part="2/2"),sample("B")]))
        self.batch = intake.scan_folder(self.folder,self.work,A)
        self.session = self.load()

    def load(self):
        return Review(self.work,self.batch,"2026","Tester")

    def window(self):
        win = Window("UA")
        self.addCleanup(win.close)
        self.addCleanup(win.hide)
        win.actor.setText("Tester")
        win.owner.setText(A)
        win.year.setText("2026")
        win.session = self.session
        win.refresh()
        win.show()
        self.app.processEvents()
        return win

    def test_shared_reload(self):
        from invoice_import.cloud import Client
        win=self.window()
        client=Client()
        win.cloud=(client,dict(name="Test",nip=A,year=2026,id="firm"))
        row=win.session.rows[0]
        record=dict(fields=dict(row["fields"],number="NEW"),decision="",reason="",checked=True)
        with patch.object(W.QMessageBox,"question",return_value=W.QMessageBox.Yes),patch.object(
                win,"run",side_effect=lambda fn,done:done(fn())),patch.object(
                client,"invoice",return_value=dict(revision=2,fields=record)):
            win.sync_invoice(False)
        self.assertEqual(win.session.rows[0]["fields"]["number"],"NEW")
        self.assertEqual(win.revisions[row["digest"]],2)

    def test_one_invoice_per_request(self):
        calls = []
        def send(payload):
            parts = payload["contents"][0]["parts"]
            self.assertEqual(len(parts),2)
            attachment = parts[1]["inlineData"]
            self.assertEqual(attachment["mimeType"],"application/pdf")
            with pdf.open(stream=base64.b64decode(attachment["data"]),filetype="pdf") as src:
                calls.append(len(src))
            raise TimeoutError
        self.assertEqual(self.session.recognize(0,send=send)["status"],"timeout")
        self.assertEqual(calls,[2])
        self.assertEqual(self.session.usage(),(1,24000))

    def test_audit_resume(self):
        s=self.session
        with self.assertRaises(ValueError):
            s.update(0,{},"exclude")
        s.update(0,dict(s.rows[0]["fields"],number="NEW"),"exclude","test")
        again=self.load()
        self.assertEqual(again.events[0]["actor"],"Tester")
        self.assertEqual(again.events[0]["before"]["fields"]["number"],"a")
        report=json.loads(again.report().read_bytes())
        self.assertEqual(report["counts"],{"exclude":1,"review":1})
        self.assertEqual(report["rows"][0]["pages"],[1,2])

    def test_p5(self):
        data=test_rules.Rules()
        data.setUp()
        r=self.session.rows[0]
        ctx=dict(firmId="x",rules=data.rules,plan=data.plan,cards={B:data.card},history=[],
                 documents={r["digest"]:data.doc})
        (self.work/"accounting.json").write_text(json.dumps(ctx))
        self.session=self.load()
        win=self.window()
        for key,val in dict(net="10",vat="2.30",gross="12.30",currency="PLN").items():
            win.edits[key].setText(val)
        win.save()
        self.assertEqual(self.session.rows[0]["status"],"draft",self.session.rows[0]["issues"])
        self.assertEqual(win.queue.count(),1)
        win.filter.setCurrentIndex(2)
        self.assertIn("202-3-1-42",win.alert.text())
        win.edits["gross"].setText("1")
        win.save()
        self.assertEqual(win.queue.count(),0)
        self.assertEqual(self.session.rows[0]["status"],"review")

    def test_language_scope(self):
        win=self.window()
        self.assertEqual(win.counter.text(),"1 / 2")
        win.draw(1)
        self.assertEqual(win.counter.text(),"2 / 2")
        win.edits["number"].setText("ABC")
        win.toggle()
        self.assertEqual(win.filter.currentText(),"Do sprawdzenia")
        self.assertEqual(win.edits["number"].text(),"ABC")
        with patch.object(W.QMessageBox,"question",return_value=W.QMessageBox.Yes):
            win.owner.setText(C)
        self.assertIsNone(win.session)
        self.assertFalse(win.edits["number"].text())
        self.assertTrue(win.preview.pixmap().isNull())

    def test_no_send(self):
        win=self.window()
        with patch.object(win,"run") as run, patch.object(win,"warn") as warn:
            win.recognize()
            warn.assert_called_once()
            win.check.setChecked(True)
            with patch.object(W.QMessageBox,"question",return_value=W.QMessageBox.No):
                win.recognize()
            run.assert_not_called()

    def test_changed_pdf(self):
        (self.work/self.session.rows[0]["output"]).write_bytes(b"bad")
        with self.assertRaises(ValueError):
            self.session.recognize(0,send=lambda p:self.fail())

    def test_role(self):
        db=self.work/"test.sqlite"
        registry.create(db,"root",[A])
        registry.grant(db,"root",A,"Tester","assistant")
        win=self.window()
        win.db=db
        with patch.object(win,"warn") as warn:
            win.statistics()
            warn.assert_called_once()
        registry.grant(db,"root",A,"Tester","manager")
        with patch.object(W.QMessageBox,"information") as info:
            win.statistics()
            info.assert_called_once()

    def test_pending(self):
        win=self.window()
        win.edits["number"].setText("X")
        win.queue.setCurrentRow(1)
        win.queue.setCurrentRow(0)
        self.assertEqual(win.edits["number"].text(),"X")
        with patch.object(win,"warn") as warn:
            win.report()
            warn.assert_called_once()
        win.save()
        self.assertFalse(win.pending)
        self.assertEqual(self.load().rows[0]["fields"]["number"],"X")

    def test_worker(self):
        from PySide6.QtCore import QEventLoop,QTimer
        win=self.window()
        win.clear()
        loop=QEventLoop()
        with patch.object(W.QFileDialog,"getExistingDirectory",return_value=str(self.work)):
            win.scan(str(self.folder),None)
            win.worker.finished.connect(loop.quit)
            QTimer.singleShot(5000,loop.quit)
            loop.exec()
        self.app.processEvents()
        self.assertEqual(win.queue.count(),2)
        self.assertTrue(win.centralWidget().isEnabled())

    def test_trade_review(self):
        from invoice_import import gemini
        fields = dict(number="F",seller="",buyer=A,issue="2026-03-01",currency="PLN",
                      net="10,00",vat="0",gross="10,00",sellerCountry="DE",buyerCountry="PL",
                      sellerVatId="DE000000001",buyerVatId="",reverseCharge="yes",
                      foreignVat="no",exception="",vatGroups=[])
        item = dict.fromkeys(gemini.ITEM_COLUMNS,"")
        item.update(description="Hosting",supply="service",net="10",gross="10")
        fields["items"] = [item]
        wire = fields.copy()
        for role in ("seller", "buyer"):
            wire[role+"Nip"] = wire.pop(role)
        self.assertEqual(set(wire),set(gemini.details_schema()["required"]))
        parsed = gemini.parse_details(json.dumps(wire),legacy=False)
        self.session.update(0,dict(parsed,kind="invoice"),checked=True)
        self.session = self.load()
        row = self.session.rows[0]
        self.assertEqual(row["direction"],"purchase")
        self.assertEqual(row["postings"],[])
        self.assertEqual(row["status"],"review")
        for reason in ("service_import_eu","reverseCharge_review","missing_groups"):
            self.assertIn(reason,row["issues"])
        win = self.window()
        self.assertEqual(win.values()["sellerVatId"],"DE000000001")
        self.assertEqual(win.values()["items"][0]["supply"],"service")
        self.assertEqual(win.values()["gross"],"10.00")
        self.assertIn("імпорт послуг",win.alert.text())
        fields.pop("exception")
        with self.assertRaises(ValueError):
            gemini.parse_details(json.dumps(fields),legacy=False)

    def test_details_normalize(self):
        from invoice_import import gemini
        fields = dict(number="F",seller=B,buyer=A,issue="2026-03-01",currency="PLN",
                      net="10,00",vat="2,30",gross="12,30")
        group = dict(rate="23",net="10,00",vat="2,30",gross="12,30")
        item = dict(group,description="Serwis",unit="szt",quantity="1,00",unitPrice="10,00",category="repairs")
        fields.update(items=[item],vatGroups=[group])
        parsed = gemini.parse_details(json.dumps(fields))
        self.assertEqual(parsed["items"][0]["net"],"10.00")
        self.assertEqual(parsed["vatGroups"][0]["vat"],"2.30")
        self.assertEqual(parsed["gross"],"12.30")
        self.assertEqual(gemini.normalize_number("1,234.56"),"1,234.56")
        item["account"]="123"
        with self.assertRaises(ValueError):
            gemini.parse_details(json.dumps(fields))

    def test_reference_only(self):
        from invoice_import.reference import preview
        data=test_rules.Rules()
        data.setUp()
        data.doc["items"][0].update(description="Opłata leasingowa",category="services")
        plan=dict(nip=C,year="2027",accounts=[
            dict(code=code,name=name,directory=directory,postingAllowed=None)
            for code,name,directory in [("403-15","Rata leasingowa",""),
                                         ("221-2","Rozliczenie naliczonego VAT",""),
                                         ("202-3-1","Dostawcy","Kontrahenci")]])
        issues,example=preview(plan,{},A,"2026",data.doc)
        self.assertIn("foreign_firm",issues)
        self.assertIn("wrong_plan",issues)
        self.assertEqual([x["account"] for x in example],["403-15","221-2","202-3-1-K"])
        plan["accounts"].pop(0)
        self.assertEqual(preview(plan,{},A,"2026",data.doc)[1],[])
        data.doc["gross"]="13"
        self.assertIn("amounts",preview(plan,{},A,"2026",data.doc)[0])

    def test_table_after_gemini(self):
        from invoice_import import gemini
        win=self.window()
        win.check.setChecked(True)
        values=dict.fromkeys(gemini.FIELDS,"1")
        item=dict.fromkeys(gemini.ITEM_COLUMNS,"1")
        values.update(items=[item,item],vatGroups=[dict.fromkeys(gemini.VAT_COLUMNS,"1")])
        with patch.object(W.QMessageBox,"question",return_value=W.QMessageBox.Yes),patch.object(
                win,"run",side_effect=lambda fn,done:done(dict(status="ok",fields=values))):
            win.recognize()
        self.assertEqual(win.values()["items"],values["items"])
        self.assertEqual(win.values()["vatGroups"],values["vatGroups"])
        self.assertFalse(win.check.isChecked())
