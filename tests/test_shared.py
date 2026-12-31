"""Synthetic shared review, two terminals, TXT read-back and Qt walkthrough."""
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch, Mock

os.environ["QT_QPA_PLATFORM"]="offscreen"
from PySide6 import QtWidgets as W
from invoice_import import shared, intake
from invoice_import.booking_ui import Booking, Edit
from invoice_import.cloud import Client
from invoice_import.demo import Demo
from invoice_import.queue_ui import Queue
from invoice_import.review import Review
from invoice_import.sync import synchronize
from invoice_import.window import Window
from test_intake import sample,packet


class Shared(unittest.TestCase):
    def setUp(self):
        self.api = Demo()
        self.firm = self.api.firm
        self.data = self.api.workspace(self.firm)
        self.rows = self.data["rows"]
        self.accounts = self.data["accounts"]
        self.cards = self.data["cards"]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def choice(self,i):
        f = self.rows[i]["fields"]["fields"]
        route,tax = shared.direction(self.firm,f)
        return dict(party=self.cards[0]["id"] if tax else None,
                    card=shared.address(self.cards[0]) if tax else dict(name="Anna Testowa",street="Testowa",house="1",
                    unit="",postalCode="00-001",city="Testowo"),payment="transfer",confirmed=True,
                    operation=f["issue"],due=f["issue"],received=f["issue"],
                    split=shared.suggest(self.accounts,route,f),vatAccount="221-2" if i==0 else "221-1")

    def approve(self,i,**edits):
        choice = dict(self.choice(i),**edits)
        checked = shared.approval(self.firm,self.accounts,self.cards,self.rows[i],choice)
        return self.api.approve(self.firm,self.rows[i],checked)

    def test_company_person_export_recovery(self):
        self.approve(0)
        self.approve(1)
        data = self.api.workspace(self.firm)
        folder = shared.export(self.api,self.firm,data,data["rows"][:2],self.root)
        purchase = (folder/"zakup.TXT").read_bytes()
        sale = (folder/"sprzedaz.TXT").read_bytes()
        self.assertIn(b"khfk=42",purchase)
        self.assertIn(b"konto=202-3-1-K",purchase)
        self.assertNotIn(b"nip=",sale)
        self.assertNotIn(b"personRef",sale)
        self.assertIn(b"Anna Testowa",sale)
        with self.assertRaisesRegex(ValueError,"stale"):
            shared.export(self.api,self.firm,data,data["rows"][:2],self.root)
        after = self.api.workspace(self.firm)
        dest = self.root/"copy"
        dest.mkdir()
        restored = shared.export(self.api,self.firm,after,after["rows"][:2],dest,batch=after["batches"][0])
        self.assertEqual((restored/"sprzedaz.TXT").read_bytes(),sale)
        self.assertEqual(len(self.api.data["batches"]),1)

    def test_corrupt_bytes_before_issue(self):
        self.approve(1)
        data = self.api.workspace(self.firm)
        with patch("invoice_import.shared.txt_writer.render",return_value=b"fail"):
            with self.assertRaises(ValueError):
                shared.export(self.api,self.firm,data,[data["rows"][1]],self.root)
        self.assertFalse(self.api.data["batches"])
        self.assertFalse(list(self.root.iterdir()))

    def test_stale_id_and_postings(self):
        self.approve(0)
        for key in ("txtId","postings","revision"):
            data = self.api.workspace(self.firm)
            row = data["rows"][0]
            row["approval"][key] = "99999"
            with self.assertRaises(ValueError):
                shared.export(self.api,self.firm,data,[row],self.root)
        self.assertFalse(self.api.data["batches"])

    def test_conflict_after_edit(self):
        r = self.rows[0]
        self.approve(0)
        with self.assertRaisesRegex(ValueError,"stale"):
            self.api.save_invoice(self.firm,dict(r["fields"],digest=r["digest"]),1)
        self.api.save_invoice(self.firm,dict(r["fields"],digest=r["digest"]),2)
        self.assertIsNone(self.api.data["rows"][0]["approval"])

    def test_advance(self):
        with self.assertRaisesRegex(ValueError,"source_review"):
            self.approve(2)
        self.rows[2]["fields"]["checked"]=True
        self.assertEqual(self.approve(2)["postings"][0]["account"],"844-2")

    def test_correct_split(self):
        split = [dict(account="402-1",amount="700"),dict(account="403-10",amount="900")]
        a = self.approve(0,split=split)
        self.assertEqual([p["account"] for p in a["postings"]],["402-1","403-10","221-2","202-3-1-42"])
        with self.assertRaisesRegex(ValueError,"split_total"):
            self.approve(0,split=split[:1])

    def test_party_checks(self):
        for change in (dict(confirmed=False),dict(card=dict(self.choice(1)["card"],name="ABC1")),
                       dict(card=dict(self.choice(1)["card"],name=self.cards[0]["name"])),
                       dict(party=self.cards[0]["id"])):
            with self.assertRaises(ValueError):
                self.approve(1,**change)
        with self.assertRaisesRegex(ValueError,"card_conflict"):
            self.approve(0,card=dict(self.choice(0)["card"],house="999"))
        self.cards[0]["address"]["needsReview"]=True
        with self.assertRaisesRegex(ValueError,"card_conflict"):
            self.approve(0)

    def test_address_supplement(self):
        card = self.choice(0)["card"]
        self.cards[0]["address"].update(dom="",ulica="Testowa 8")
        self.approve(0,card=card)
        self.assertEqual(self.cards[0]["address"]["dom"],"")

    def test_new_company(self):
        self.cards.clear()
        c = dict(name="Firma Test",street="Test",house="3",unit="",postalCode="00-001",city="Test")
        choice = dict(party=None,card=c,confirmed=True,operation="2026-12-10",due="2026-12-12",
                      received="2026-12-12",payment="transfer",vatAccount="221-2",
                      split=[dict(account="403-10",amount="1600")])
        a = shared.approval(self.firm,self.accounts,self.cards,self.rows[0],choice)
        self.assertEqual(a["card"]["nip"],"0000000023")
        self.assertEqual(a["postings"][-1]["account"],"202-3-1-K")

    def test_tax_and_account_guards(self):
        for args in (dict(payment="cash"),dict(due="00"),dict(vatAccount="221-9"),
                     dict(split=[dict(account="201-3-1",amount="1600")])):
            with self.assertRaises(ValueError):
                self.approve(0,**args)
        f = self.rows[0]["fields"]["fields"]
        for key,value in (("currency","EUR"),("kind","correction"),("vat","12"),("sellerCountry","DE")):
            with patch.dict(f,{key:value}),self.assertRaises(ValueError):
                self.approve(0)

    def test_rpc_scope(self):
        c = Client()
        with patch.object(c,"call",return_value=[]) as call:
            c.approve(self.firm,self.rows[0],{})
            self.assertEqual(call.call_args.args[1]["expected"],1)
            c.issue(self.firm,[{"id":"test","revision":2}])
            self.assertEqual(call.call_args.args[0],"/rest/v1/rpc/issue_test")
            c.heads(self.firm)
            self.assertIn("company_id=eq."+self.firm["id"],call.call_args.args[0])

    def test_auth_renewal(self):
        c = Client()
        c.remember(dict(access_token="old",refresh_token="renew",expires_in=1))
        with patch("invoice_import.cloud.http.client.HTTPSConnection") as factory:
            conn = factory.return_value
            reply = conn.getresponse.return_value
            reply.status = 200
            reply.read.side_effect = [b'{"access_token":"new","refresh_token":"rotated"}', b'[]']
            c.heads(self.firm)
            self.assertEqual(conn.request.call_count,2)
            self.assertEqual(conn.request.call_args.args[-1]["Authorization"],"Bearer new")
            self.assertEqual(c.refresh_token,"rotated")
            c.logout()
            self.assertFalse(c.token or c.refresh_token)

    def test_reuse_person(self):
        first = self.approve(1)
        data = self.api.workspace(self.firm)
        r = data["rows"][1]
        choice = shared.approval(self.firm,self.accounts,data["cards"],r,first)
        second = self.api.approve(self.firm,r,choice)
        self.assertEqual(first["txtId"],second["txtId"])
        self.assertEqual(len(self.api.data["ids"]),1)

    def test_dominant_category_or_tie(self):
        f = dict(net="2500",items=[dict(category="rent",net="500")]*3+[dict(category="energy",net="1000")])
        self.assertEqual(shared.suggest(self.accounts,"purchase",f)[0]["account"],"403-10")
        f["items"].pop(0)
        with self.assertRaisesRegex(ValueError,"category_tie"):
            shared.suggest(self.accounts,"purchase",f)

    def test_auto_sync_two_clients(self):
        api = Mock()
        db = {}
        def send(firm,row,rev):
            key = row["digest"]
            self.assertEqual(rev,db.get(key,{}).get("revision",0))
            db[key] = dict(revision=rev+1,fields=Client.payload(firm,row))
            return db[key]
        api.save_invoice.side_effect = send
        api.scoped.side_effect = lambda *_:[dict(digest=k,revision=r["revision"]) for k,r in db.items()]
        api.invoice.side_effect = lambda firm,key:db.get(key)
        source = self.root/"input"
        source.mkdir()
        (source/"one.pdf").write_bytes(packet([sample("A")]))
        def load(work):
            batch = intake.scan_folder(source,self.root/work,self.firm["nip"])
            return Review(self.root/work,batch,"2026","Tester")
        def sync(s):
            return synchronize(s,api,self.firm)
        a = load("a")
        self.assertEqual(sync(a)["saved"],1)
        b = load("b")
        sync(b)
        self.assertEqual(api.save_invoice.call_count,1)
        a.update(0,dict(a.rows[0]["fields"],number="NEW"),firm=self.firm["id"])
        self.assertEqual(sync(load("a"))["saved"],1)
        self.assertEqual(sync(b)["loaded"],1)
        self.assertEqual(b.rows[0]["fields"]["number"],"NEW")
        a.update(0,dict(a.rows[0]["fields"],number="LOCAL"),firm=self.firm["id"])
        self.assertEqual(sync(a)["conflict"],1)
        self.assertEqual(a.rows[0]["fields"]["number"],"LOCAL")
        self.assertEqual(api.save_invoice.call_count,2)

    def test_document_filters_and_local_proforma(self):
        app = W.QApplication.instance() or W.QApplication([])
        win = Window("UA")
        self.addCleanup(win.close)
        q = Queue(win,self.api,self.firm)
        self.addCleanup(q.reject)
        while q.worker:
            app.processEvents()
        q.direction.setCurrentIndex(q.direction.findData("sale"))
        self.assertEqual(len(q.visible),2)
        q.kind.setCurrentIndex(q.kind.findData("advance"))
        self.assertEqual(q.visible[0]["fields"]["fields"]["number"],"ZAL/12/003")
        q.filter.setCurrentIndex(q.filter.findData("draft"))
        self.assertFalse(q.visible)
        q.clear_filters()
        self.assertEqual(len(q.visible),3)
        source = self.root/"in"
        source.mkdir()
        (source/"one.pdf").write_bytes(packet([sample("PF",kind="Faktura pro forma")]))
        batch = intake.scan_folder(source,self.root/"work",self.firm["nip"])
        win.session = Review(self.root/"work",batch,"2026","Tester")
        win.filter.setCurrentIndex(1)
        win.kind_filter.setCurrentIndex(win.kind_filter.findData("proforma"))
        self.assertEqual(win.visible,[0])
        self.assertEqual(win.session.rows[0]["status"],"proforma")
        self.assertFalse(win.recognize_button.isEnabled())
        api = Mock()
        api.scoped.return_value = []
        self.assertEqual(synchronize(win.session,api,self.firm)["local"],1)
        api.save_invoice.assert_not_called()

    def test_matching_pdf_in_both_editors(self):
        from invoice_import.pdf_ui import verified_file
        app = W.QApplication.instance() or W.QApplication([])
        win = Window("PL")
        self.addCleanup(win.close)
        source = self.root/"in"
        source.mkdir()
        file = source/"mixed.pdf"
        file.write_bytes(packet([sample("PF",kind="Proforma"),sample("FV/12/001",part="1/2"),
                                 sample("FV/12/001",part="2/2")]))
        work = self.root/"work"
        batch = intake.scan_folder(source,work,self.firm["nip"])
        win.session = Review(work,batch,"2026","Tester")
        doc = win.session.rows[1]
        self.api.data["rows"][0]["digest"] = doc["digest"]
        q = Queue(win,self.api,self.firm)
        self.addCleanup(q.reject)
        while q.worker:
            app.processEvents()
        for dialog in (Edit(q,q.visible[0]),Booking(q,q.visible[0])):
            self.assertEqual(len(dialog.pdf.doc),2)
            dialog.pdf.draw(1)
            self.assertEqual(dialog.pdf.counter.text(),"2 / 2")
            self.assertFalse(dialog.pdf.image.pixmap().isNull())
            self.assertIn("FV/12/001",dialog.pdf.doc[1].get_text())
            dialog.reject()
        win.session = None
        with self.assertRaisesRegex(ValueError,"changed"):
            verified_file(file,doc["digest"])
        missing = Edit(q,q.visible[0]).pdf
        self.assertIsNone(missing.doc)
        missing.load(file)
        self.assertIsNone(missing.doc)
        missing.load(work/doc["output"])
        self.assertEqual(len(missing.doc),2)
        self.assertEqual(len(Booking(q,q.visible[0]).pdf.doc),2)

    def test_embedded_queue_folder(self):
        app = W.QApplication.instance() or W.QApplication([])
        win = Window("UA")
        win.cloud = self.api,self.firm
        win.show()
        self.addCleanup(win.close)
        win.workspace()
        q = win.queue_page
        while q.worker:
            app.processEvents()
        self.assertIs(q.window(),win)
        self.assertTrue(q.isVisible())
        row = q.visible[0]
        fields = row["fields"]["fields"]
        history = self.root/"list.csv"
        history.write_text("NIP firmy;NIP sprzedawcy;Numer faktury;Data wystawienia\n"+
            ";".join([self.firm["nip"],fields["seller"],fields["number"],fields["issue"]]),encoding="utf-8")
        with patch.object(W.QFileDialog,"getOpenFileNames",return_value=([str(history)],"")),patch.object(win,"warn") as warn:
            q.pick_history()
            warn.assert_not_called()
            self.assertTrue(q.listed(row))
            with patch.object(q,"selected",return_value=[row]):
                q.export()
            warn.assert_called_once_with("symfonia_match")
        (self.root/"subfolder").mkdir()
        path = self.root/"a.pdf"
        path.write_bytes(packet([sample("A")]))
        with patch.object(W.QFileDialog,"getExistingDirectory",return_value=str(self.root)),patch.object(win,"check_pdfs") as check:
            q.pick_folder()
            check.assert_called_once_with([path])
        self.assertIsNone(win.queue_page)
        self.assertEqual(win.stack.currentIndex(),0)

    def test_ksef_other_firm(self):
        from invoice_import import quick
        from test_core import A,B,C
        selected = self.root/"a.pdf"
        selected.write_bytes(packet([f"Krajowy System e-Faktur\nNumer Faktury:\nFV/1\nFaktura podstawowa\nSprzedawca\nPrefiks VAT: PL\nNIP: {B}\nNabywca\nNIP: {C}\nFaktura dotyczy JST\nData wystawienia, art. 1: 01.03.2026\n1 z 2",
                                     "Sprawdz fakture w KSeF!\n2 z 2"]))
        api = Mock()
        api.sources.return_value = (dict(nip=A,year="2026",accounts=[]),{})
        api.scoped.return_value = []
        firm = dict(self.firm,nip=A)
        s = quick.prepare([selected],api,firm,"Tester",root=self.root/"checks")
        self.assertEqual(s.matches,{0:"foreign_firm"})
        self.assertEqual(s.rows[0]["pages"],[1,2])
        self.assertEqual(quick.identity(s.rows[0]["fields"]),(B,"2026","FV/1"))
        with self.assertRaisesRegex(ValueError,"foreign_firm"):
            s.recognize(0,send=Mock())
        self.assertEqual(synchronize(s,api,firm,only=0)["local"],1)
        api.invoice.assert_not_called()
        api.save_invoice.assert_not_called()
        batch = intake.scan_folder(self.root,self.root/"work",B)
        self.assertEqual(batch["files"]["a.pdf"]["documents"][0]["route"],"sale")

    def test_symfonia_csv(self):
        from invoice_import import quick
        from test_core import A,B
        api = Mock()
        api.sources.return_value = (dict(nip=A,year="2026",accounts=[]),{})
        api.scoped.return_value = []
        firm = dict(self.firm,nip=A)
        p = self.root/"list.csv"
        p.write_text(f"NIP firmy;NIP sprzedawcy;Numer faktury;Data wystawienia\n{A};{B};FV/42;01.03.2026",encoding="utf-8-sig")
        keys = quick.read_history(p,firm)
        for other in (dict(firm,nip=B),dict(firm,year=2025)):
            with self.assertRaises(ValueError):
                quick.read_history(p,other)
        doc = self.root/"invoice.pdf"
        doc.write_bytes(packet([sample("FV/42"),sample("FV/43")]))
        s = quick.prepare([doc],api,firm,"Tester",root=self.root/"checks",history=keys)
        self.assertEqual(s.matches,{0:"symfonia_match",1:"draft"})
        s.update(0,s.rows[0]["fields"],checked=True,firm=firm["id"])
        self.assertEqual(synchronize(s,api,firm,only=0)["local"],1)
        api.save_invoice.assert_not_called()

    def test_selected_pdf_check(self):
        from invoice_import import quick
        src = self.root/"in"
        src.mkdir()
        (src/"skip.pdf").write_bytes(b"not selected")
        (src/"other").mkdir()
        selected = src/"selected.pdf"
        selected.write_bytes(packet([sample("A"),sample("B"),sample("C",kind="Pro forma"),
                                     sample("D").replace("2026","2025")]))
        api = Mock()
        api.sources.return_value = (dict(nip=self.firm["nip"],year="2026",accounts=self.accounts),{})
        api.scoped.return_value = [dict(digest="0"*64,seller_nip="0000000023",issued="2026-03-01",
                                        number="B",batch_id=None)]
        s = quick.prepare([selected],api,self.firm,"Tester",root=self.root/"checks")
        self.assertEqual(len(s.rows),4)
        self.assertEqual(list(s.matches.values()),["draft","duplicate_candidate","proforma","outside_year"])
        with patch.object(s,"recognize",return_value=dict(status="ok",fields=self.rows[0]["fields"]["fields"])):
            self.assertEqual(quick.recognize(s,[0]),(1,"ok"))
        synchronize(s,api,self.firm)
        api.save_invoice.assert_not_called()
        api.invoice.return_value = None
        api.save_invoice.return_value = dict(revision=1)
        s.update(0,s.rows[0]["fields"],checked=True,firm=self.firm["id"])
        self.assertEqual(synchronize(s,api,self.firm,only=0)["saved"],1)
        api.save_invoice.assert_called_once()
        api.scoped.return_value[0].update(digest=s.rows[0]["digest"],batch_id="issued")
        self.assertEqual(quick.compare(s,api,self.firm)[0],"file_created")

    def test_pick_files_from_company(self):
        from invoice_import import quick
        app = W.QApplication.instance() or W.QApplication([])
        win = Window("UA")
        self.addCleanup(win.close)
        api = Mock()
        api.sources.return_value = (dict(nip=self.firm["nip"],year="2026",accounts=self.accounts),{})
        api.scoped.return_value = []
        win.actor.setText("Tester")
        win.cloud = api,self.firm
        src = self.root/"in"
        src.mkdir()
        paths = [src/"a.pdf",src/"b.pdf"]
        for i,path in enumerate(paths):
            path.write_bytes(packet([sample(str(i))]))
        prepare = quick.prepare
        with patch.object(quick,"prepare",side_effect=lambda *a,**kw:prepare(*a,**kw,root=self.root/"checks")),patch.object(
                W.QMessageBox,"question",return_value=W.QMessageBox.No),patch.object(win,"warn") as warn:
            win.check_pdfs(paths)
            while win.worker:
                app.processEvents()
            warn.assert_not_called()
        self.assertEqual(win.queue.count(),2)
        self.assertEqual(win.session.matches,{0:"draft",1:"draft"})
        self.assertTrue(win.session.rows[0]["output"])
        api.save_invoice.assert_not_called()

    def test_queue_walkthrough(self):
        app = W.QApplication.instance() or W.QApplication([])
        win = Window("PL")
        self.addCleanup(win.close)
        q = Queue(win,self.api,self.firm,True)
        self.addCleanup(q.reject)
        def wait():
            while q.worker:
                app.processEvents()
        wait()
        self.assertEqual(len(q.visible),3)
        q.search.setText("Biuro")
        self.assertEqual(len(q.visible),2)
        q.search.clear()
        for row in q.visible[:2]:
            b = Booking(q,row)
            b.confirm.setChecked(True)
            b.validate()
            self.api.approve(self.firm,row,b.choice)
        with patch.object(W.QApplication,"activeModalWidget",return_value=q):
            q.poll()
            wait()
        q.select_ready()
        self.assertEqual(len(q.selected()),2)
        self.assertTrue(q.issue.isEnabled())
        edit = Edit(q,q.visible[2])
        edit.check.setChecked(True)
        edit.save()
        self.assertTrue(edit.result_row["checked"])
        with patch.object(W.QMessageBox,"question",return_value=W.QMessageBox.Yes),patch.object(
                W.QMessageBox,"information"),patch.object(W.QFileDialog,"getExistingDirectory",return_value=str(self.root)):
            q.export()
            wait()
        self.assertEqual(q.batches.rowCount(),1)
        self.assertIn("sprzedaz.TXT",q.file_list.text())
        self.assertIn("FV/12/001",q.file_list.text())
        self.assertEqual(q.directory.rowCount(),2)
        self.assertEqual(q.log.rowCount(),6)
        self.assertFalse(q.book.isEnabled())
        with patch.object(W.QMessageBox,"question",return_value=W.QMessageBox.Yes):
            q.reset_demo()
            wait()
        self.assertEqual(q.batches.rowCount(),0)
        self.assertEqual(len(q.visible),3)
