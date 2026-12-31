import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from copy import deepcopy
os.environ["QT_QPA_PLATFORM"]="offscreen"
from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt
from invoice_import import delivery, intake, txt_writer, txt_verify
from invoice_import.review import Review
from invoice_import.window import Window
from invoice_import.delivery_ui import DeliveryDialog
from test_core import A,B
from test_intake import sample,packet
import test_rules


class Delivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name)/"in"
        folder.mkdir()
        self.work=folder.parent/"work"
        (folder/"batch.pdf").write_bytes(packet([sample("a"),sample("b"),sample("c",A,B),sample("d",A,B)]))
        self.batch=intake.scan_folder(folder,self.work,A)
        data=test_rules.Rules()
        data.setUp()
        data.plan["company"]="Próba"
        for key,policy in data.rules.items():
            policy.update(register="TEST",symbol=key)
        data.doc["dates"].update(operation="2026-03-01",received="2026-03-02",due="2026-04-01",vatPeriod="2026-03")
        data.doc["payment"]="transfer"
        (self.work/"kontrahenci.txt").write_text(
            f"Info{{\nNIP={A}\n}}\nKontrahent{{\npozycja=42\naktywny=1\nnazwa=Test\nNIP={B}\n}}\n")
        self.ctx=dict(txtIds=dict(nip=A,byNip={B:"700000007"}),plan=data.plan,rules=data.rules,firmId="x",history=[],cards={B:data.card},documents={})
        for i,row in enumerate(self.load().rows):
            if i==2:
                data.sale()
            self.ctx["documents"][row["digest"]]=deepcopy(data.doc)
        self.write_context()
        self.s=self.load()
        for i,row in enumerate(self.s.rows):
            fields=dict(row["fields"],net="10",vat="2.30",gross="12.30",currency="PLN")
            if i==3:
                fields["kind"]="advance"
            self.s.update(i,fields)
        self.assertEqual(len(delivery.candidates(self.s)[0]),4)

    def load(self):
        return Review(self.work,self.batch,"2026","Tester")

    def write_context(self):
        (self.work/"accounting.json").write_text(json.dumps(self.ctx))

    def test_person_sale(self):
        from invoice_import import fk_cards
        ref="00000000-0000-4000-8000-000000000001"
        key="person:"+ref
        buyer=self.ctx["documents"][self.s.rows[2]["digest"]]["buyer"]
        buyer.pop("nip")
        buyer.pop("name")
        buyer.update(personName="Jan Testowy",personRef=ref)
        self.ctx["cards"][key]=dict(name=buyer["personName"],personRef=ref,new=True,
            **{k:buyer[k] for k in ("street","house","postalCode","city")})
        self.ctx["txtIds"].update(next=700000001,reserved=["700000001"])
        self.write_context()
        self.s=self.load()
        self.s.update(2,dict(self.s.rows[2]["fields"],buyer=""),checked=True)
        records,report=delivery.candidates(self.s)
        self.assertIn(2,records,report[2])
        rec=records[2][1]
        kid=rec["card"]["txtId"]
        self.assertTrue(fk_cards.available_format(int(kid)))
        self.assertGreater(int(kid),700000001)
        owner=dict(nip=A,name="Test")
        raw=txt_writer.render(owner,"sale",[rec])
        self.assertNotIn(b"nip=",raw.lower())
        self.assertNotIn(ref.encode(),raw)
        txt_verify.verify(raw,owner,"sale",[rec])
        delivery.create(self.s,[2])
        ids=fk_cards.prepare_ids(self.ctx["txtIds"],self.ctx["cards"],delivery.history(self.s))
        self.assertEqual(ids["byPerson"][key],kid)
        rec["card"]["city"]="Other"
        with self.assertRaises(ValueError):
            txt_verify.verify(raw,owner,"sale",[rec])

    def test_roundtrip(self):
        folder=delivery.create(self.s,[0,1,2,3])
        self.assertEqual({p.name for p in folder.glob("*.TXT")},set(delivery.FILES.values()))
        self.assertEqual((folder/"zakup.TXT").read_bytes().count(b"Dokument{"),2)
        self.assertIn(b"\r\n",(folder/"sprzedaz.TXT").read_bytes())
        self.assertFalse((folder/"zaliczki.TXT").exists())
        sale=(folder/"sprzedaz.TXT").read_bytes()
        self.assertEqual(sale.count(b"obsluguj jak=F vat  PL PLN sprzedaz"),2)
        self.assertIn(b"konto=840",sale)
        self.assertIn(b"konto=201-3-1-K",sale)
        self.assertFalse(delivery.candidates(self.load())[0])

    def test_corruption(self):
        rec=delivery.candidates(self.s)[0][0][1]
        owner=dict(nip=A,name="Próba")
        raw=txt_writer.render(owner,"purchase",[rec])
        for before,after in [(b"khid=700000007",b"khid=700000008"),(b"khfk=42",b"khfk=43"),(b"konto=401",b"konto=402"),
                (b"vat=2.30",b"vat=2.31"),(b"IdDlaRozliczen=1",b"IdDlaRozliczen=2"),(b"12.30",b"12,30"),
                (b"nazwa=Test",b"nazwa=Other"),(b"F210_TEST_ONLY",b"F210"),
                (b"netto=10.00",b"netto=11.00"),(b"\n",b"\r\n")]:
            with self.subTest(field=before),self.assertRaises(ValueError):
                txt_verify.verify(raw.replace(before,after,1),owner,"purchase",[rec])
        for bad in (raw[:-3],raw+raw):
            with self.assertRaises(ValueError):
                txt_verify.verify(bad,owner,"purchase",[rec])

    def test_trade_block(self):
        rec=delivery.candidates(self.s)[0][0][1]
        owner=dict(nip=A,name="Test")
        raw=txt_writer.render(owner,"purchase",[rec])
        txt_verify.verify(raw,owner,"purchase",[rec])
        rec["doc"]["foreignVat"]="yes"
        with self.assertRaisesRegex(ValueError,"tax_review"):
            txt_verify.verify(raw,owner,"purchase",[rec])

    def test_atomic_block(self):
        render=txt_writer.render
        def damaged(*args):
            raw=render(*args)
            return raw[:-2] if len(args[2])>1 else raw
        with patch.object(txt_writer,"render",side_effect=damaged),self.assertRaises(ValueError):
            delivery.create(self.s,[2,0,1])
        self.assertEqual(list((self.work/"txt").iterdir()),[])

    def test_partial(self):
        folder=delivery.create(self.s,[0,1])
        batch=delivery.history(self.s)[0]
        a,b=batch["documents"]
        self.assertEqual(batch["report"][2]["status"],"not_selected")
        for decisions in ({a:("accepted","")},{a:("accepted",""),b:("unknown","")},
                          {a:("accepted",""),b:("rejected","")}):
            with self.assertRaises(ValueError):
                delivery.confirm(self.s,folder.name,decisions)
        decisions={a:("accepted",""),b:("rejected","test")}
        self.assertEqual(delivery.confirm(self.s,folder.name,decisions),"partial")
        with self.assertRaises(ValueError):
            delivery.confirm(self.s,folder.name,decisions)
        with self.assertRaises(ValueError):
            delivery.create(self.load(),[0,1])
        retry=delivery.create(self.load(),[1])
        self.assertEqual(list(json.loads((retry/"batch.json").read_bytes())["documents"]),[b])
        self.assertEqual(delivery.confirm(self.s,retry.name,{b:("accepted","")}),"full")
        self.assertEqual(set(delivery.candidates(self.s)[0]),{2,3})

    def test_failed(self):
        folder=delivery.create(self.s,[0])
        key=next(iter(delivery.history(self.s)[0]["documents"]))
        self.assertEqual(delivery.confirm(self.s,folder.name,{key:("rejected","test")}),"failed")
        self.assertIn(0,delivery.candidates(self.s)[0])

    def test_disk_change(self):
        folder=delivery.create(self.s,[0])
        (folder/"zakup.TXT").write_bytes(b"broken")
        with self.assertRaises(ValueError):
            delivery.confirm(self.s,folder.name,{})
        with self.assertRaises(ValueError):
            delivery.create(self.s,[1])

    def test_review_and_split(self):
        row=self.s.rows[0]
        self.s.update(0,dict(row["fields"],number="NEW",
                     split=[dict(account="401",amount="6"),dict(account="402",amount="4")]))
        self.s.update(1,self.s.rows[1]["fields"],"defer","later")
        with self.assertRaises(ValueError):
            delivery.create(self.s,[0,1])
        folder=delivery.create(self.s,[0])
        raw=(folder/"zakup.TXT").read_bytes()
        self.assertIn(b"FK nazwa=NEW",raw)
        self.assertEqual(raw.count(b"zapis{"),4)
        self.assertEqual(raw.count(b"rejestr{"),1)

    def test_multiple_rates(self):
        row=self.s.rows[0]
        groups=[test_rules.item(10,"2.30","12.30"),test_rules.item(10,"0.80","10.80","8"),
                test_rules.item(2,0,2,"ZW")]
        self.s.update(0,dict(row["fields"],items=groups,vatGroups=groups,net="22",vat="3.10",gross="25.10"))
        raw=(delivery.create(self.s,[0])/"zakup.TXT").read_bytes()
        self.assertEqual(raw.count(b"rejestr{"),3)
        self.assertEqual(raw.count(b"pozycja vat{"),1)

    def test_stale(self):
        self.ctx["rules"]["purchase"]["settlement"]="201-3-1"
        self.write_context()
        with self.assertRaises(ValueError):
            delivery.create(self.s,[0])
        self.assertNotIn(0,delivery.candidates(self.load())[0])

    def test_illustration(self):
        self.s.reference=True
        with self.assertRaises(ValueError):
            delivery.create(self.s,[0])

    def test_unsafe(self):
        for number in ("ABC=H","ABC{","ABC😀"):
            self.s.update(0,dict(self.s.rows[0]["fields"],number=number))
            with self.assertRaises(ValueError):
                delivery.create(self.s,[0])

    def test_block_bad_field_only(self):
        self.s.update(0,dict(self.s.rows[0]["fields"],number="NEW😀"))
        available,report=delivery.candidates(self.s)
        self.assertNotIn(0,available)
        self.assertEqual(report[0]["issues"],["encoding"])
        self.assertTrue((delivery.create(self.s,[1])/"zakup.TXT").exists())

    def test_pending_changed_number(self):
        delivery.create(self.s,[0])
        self.s.update(0,dict(self.s.rows[0]["fields"],number="CHANGED"))
        self.assertNotIn(0,delivery.candidates(self.s)[0])

    def test_dialog(self):
        win=Window("UA")
        self.addCleanup(win.close)
        win.session=self.s
        dialog=DeliveryDialog(win)
        self.assertEqual(dialog.list.count(),4)
        dialog.list.item(1).setCheckState(Qt.Checked)
        with patch.object(W.QMessageBox,"information"),patch.object(W.QMessageBox,"question",return_value=W.QMessageBox.Yes):
            dialog.create()
            self.assertEqual(dialog.table.rowCount(),1)
            dialog.table.cellWidget(0,1).setCurrentIndex(1)
            dialog.confirm()
        self.assertFalse(dialog.commit.isEnabled())

    def test_purchase_advance_single(self):
        self.s.update(0,dict(self.s.rows[0]["fields"],kind="advance"))
        folder=delivery.create(self.s,[0])
        raw=(folder/"zakup.TXT").read_bytes()
        self.assertIn(b"obsluguj jak=F vat  PL PLN zakup",raw)
        self.assertIn(b"konto=202-3-1-K",raw)
        self.assertIn(b"transakcja{\r\nidDlaRozliczen=2",raw)
        self.assertEqual(raw.count(b"Dokument{"),1)
        self.assertNotIn(b"obsluguj jak=advance",raw)

    def test_wrong_directory(self):
        path=self.work/"kontrahenci.txt"
        path.write_text(path.read_text().replace(A,B))
        with self.assertRaisesRegex(ValueError,"directory_owner"):
            delivery.create(self.s,[0])

    def test_position_and_duplicates(self):
        path=self.work/"kontrahenci.txt"
        data=path.read_text()
        path.write_text(data.replace("pozycja=42","pozycja=99"))
        self.assertIn("directory_position",delivery.candidates(self.load())[1][0]["issues"])
        path.write_text(data+"Kontrahent{\n"+data.split("Kontrahent{\n")[1].replace("42","99"))
        self.assertIn("directory_duplicate",delivery.candidates(self.load())[1][0]["issues"])

    def test_stale_card_file(self):
        path=self.work/"kontrahenci.txt"
        path.write_text(path.read_text()+"\n")
        with self.assertRaisesRegex(ValueError,"stale_directory"):
            delivery.create(self.s,[0])

    def test_new_and_missing(self):
        path=self.work/"kontrahenci.txt"
        path.write_text(path.read_text().replace("nazwa=Test","nazwa=Other").replace(B,""))
        self.assertNotIn(0,delivery.candidates(self.load())[0])
        self.ctx["cards"][B].pop("fk")
        self.ctx["cards"][B]["new"]=True
        self.write_context()
        raw=(delivery.create(self.load(),[0])/"zakup.TXT").read_bytes()
        self.assertNotIn(b"fk_ident=",raw)
        self.assertNotIn(b"khfk=",raw)
        self.assertIn(b"khid=700000007",raw)
        self.assertIn(b"konto=202-3-1-K",raw)

    def test_foreign_id_map(self):
        self.ctx["txtIds"]["nip"]=B
        self.write_context()
        self.assertIn("id_owner",delivery.candidates(self.load())[1][0]["issues"])

    def test_book(self):
        self.s.book_path=self.work/"ids.json"
        entry=dict(txtId="700000007",amsKey=str(700000007-65535),source="new",nip=B,name="Test")
        book={"firms":{A:{"fk":{"42":entry}}}}
        self.s.book_path.write_text(json.dumps(book))
        self.s.directory_token=None
        self.assertIn(0,delivery.candidates(self.s)[0])
        entry["amsKey"]="1"
        self.s.book_path.write_text(json.dumps(book))
        with self.assertRaisesRegex(ValueError,"txt_id"):
            delivery.candidates(self.s)
