import os
os.environ["QT_QPA_PLATFORM"]="offscreen"
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from PySide6 import QtWidgets as W
from invoice_import.cloud import Client, prepare
from invoice_import.company_ui import Companies
from invoice_import.window import Window
from test_core import A,B


class Cloud(unittest.TestCase):
    def test_prepare(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/"cards.txt"
            p.write_text(f"Info{{\nNIP={A}\n}}\nKontrahent{{\npozycja=42\naktywny=1\nnazwa=Test\nNIP=\nulica=Test\n}}\n")
            plan=dict(nip=A,year="2026",accounts=[dict(code="401",name="Costs")])
            with patch("invoice_import.reference.read_plan",return_value=plan):
                data=prepare("Test",A,"2026","plan.pdf",p)
                self.assertEqual(data["contractors"][0]["address"]["ulica"],"Test")
                self.assertEqual(data["contractors"][0]["nip"],"")
                with self.assertRaises(ValueError):
                    prepare("Test",A,"2025","plan.pdf",p)
                plan["nip"]=B
                with self.assertRaises(ValueError):
                    prepare("Test",B,"2026","plan.pdf",p)

    def test_shared_fields(self):
        client=Client()
        company=dict(id="company",nip=A,year=2026)
        row=dict(digest="a"*64,fields=dict(seller=B,buyer=A,issue="2026-03-01",number="X"),
                 checked=True,reason="",decision="")
        with patch.object(client,"call",return_value={"revision":2}) as call:
            self.assertEqual(client.save_invoice(company,row,1)["revision"],2)
            self.assertEqual(call.call_args.args[1]["expected"],1)
            row["fields"]["buyer"]=B
            with self.assertRaises(ValueError):
                client.save_invoice(company,row,2)
            call.assert_called_once()

    def test_sources(self):
        company=dict(id="company",nip=A,year=2026)
        client=Client()
        with patch.object(client,"call",side_effect=[[{"details":{"code":"401"}}],
                [{"nip":B,"fk_position":i} for i in range(500)],[{"nip":B,"fk_position":501}]]):
            plan,cards=client.sources(company)
            self.assertEqual(len(cards[B]),500)
            self.assertEqual(plan["year"],"2026")

    def test_denied(self):
        client=Client()
        with patch.object(client,"call") as call:
            for role in ("","assistant","accountant"):
                client.role=role
                with self.assertRaises(ValueError):
                    client.create({})
            call.assert_not_called()

    def test_login_ui(self):
        app=W.QApplication.instance() or W.QApplication([])
        window=Window("UA")
        for role in ("admin","manager","accountant"):
            dialog=Companies(window)
            dialog.email.setText("test@example.invalid")
            dialog.password.setText("example")
            with patch.object(dialog.client,"call",side_effect=[{"access_token":"fake"},[{"role":role}],[],[dict(id="test",name="Test",nip=A,year=2026)]]):
                dialog.sign(False)
                while dialog.worker:
                    app.processEvents()
                self.assertEqual(dialog.group.isHidden(),role=="accountant")
                self.assertEqual(dialog.assign.isHidden(),role=="accountant")
                self.assertTrue(dialog.assign.isEnabled())
                self.assertEqual(dialog.manager.isHidden(),role!="admin")
                self.assertFalse(dialog.password.text())
                self.assertEqual(dialog.settings.isHidden(),role=="accountant")
                dialog.client.hidden={"test"}
                dialog.apply_visibility()
                self.assertTrue(dialog.list.item(0).isHidden())
                self.assertFalse(dialog.assign.isEnabled())
                dialog.client.hidden.clear()
                dialog.apply_visibility()
                self.assertFalse(dialog.list.item(0).isHidden())
            dialog.open_company()
            self.assertEqual(dialog.selected["nip"],A)
            dialog.close()
        window.close()
