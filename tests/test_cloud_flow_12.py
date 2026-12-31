"""New synthetic fixtures. Real local Tesseract, no external traffic."""
from invoice_import import intake, recheck, quick, shared
from invoice_import.demo import Demo
from types import SimpleNamespace
import pymupdf as pdf
import unittest
from pathlib import Path


def document(title, label, scan):
    with pdf.open() as doc:
        page=doc.new_page()
        for x,y,text in [(45,65,title),(260,125,label),(45,230,"Sprzedawca"),(45,260,"NIP 0000000017"),
                         (310,230,"Nabywca"),(310,260,"Firma Test"),(45,420,"Razem do zaplaty 922,50 PLN")]:
            for n,line in enumerate(text.split("|")):
                page.insert_text((x,y+24*n),line,fontsize=15)
        if not scan:
            return doc.tobytes()
        with pdf.open() as image:
            image.new_page().insert_image(page.rect,stream=page.get_pixmap(dpi=170).tobytes("png"))
            return image.tobytes()


class Flow(unittest.TestCase):
    def test_scans_and_layouts(self):
        for title,label,scan in [("Faktura VAT 38/11/2026","Data wystawienia 27-11-2026",True),
                                 ("Numer faktury: FV/20","Data wystawienia:|27.11.2026",True),
                                 ("Faktura nr 443/2026","Issue date: 2026-11-27",False)]:
            with self.subTest(layout=title):
                data=document(title,label,scan)
                with pdf.open(stream=data,filetype="pdf") as doc:
                    self.assertEqual(not doc[0].get_text().strip(),scan)
                    detected=intake.read_page(doc[0],intake.tesseract)
                    self.assertEqual(detected["method"],"ocr" if scan else "text")
                result=recheck.check_issue(data,dict(status="ok",fields=dict(issue="2026-11-27",seller="0000000017",buyerName="Firma Test",currency="PLN",gross="922.50")))
                self.assertTrue(result["issueCheck"]["confirmed"],result["issueCheck"])

    def fixture(self):
        client=Demo()
        client.profile={"approve":True}
        client.data["ids"].append(dict(contractor_id=client.data["cards"][0]["id"],txt_id=700000003))
        session=SimpleNamespace(remote=(client,client.firm),rows=[],matches={},history_keys=set(),
                                owner=client.firm["nip"],year="2026",register=[])
        session.persist=lambda rows,events:setattr(session,"rows",rows)
        session.events=[]
        for i,row in enumerate(client.data["rows"][:2]):
            f=row["fields"]["fields"]
            prefix="buyer" if i else "seller"
            for k,v in shared.address(client.data["cards"][0]).items():
                f[prefix+k[0].upper()+k[1:]]=v
            if i:
                f["buyerName"]="Test Osoba"
            f.update(operation=f["issue"],payment="transfer",sellerCountry="PL",buyerCountry="PL",
                     reverseCharge="no",foreignVat="no",exception="")
            for item in f["items"]:
                item["supply"]="service"
            session.rows.append(dict(row["fields"],digest=row["digest"],output="test.pdf",source=[],
                sync=dict(revision=1,dirty=False,firm=client.firm["id"])))
            session.matches[i]="draft"
        return session

    def test_booking_export(self):
        from tempfile import TemporaryDirectory
        s=self.fixture()
        for i,row in enumerate(s.rows):
            ok,reasons=quick.can_auto_accept(s,i,row["fields"],issue_check={"confirmed":True})
            self.assertTrue(ok,reasons)
        quick.approve_saved(s,[0,1])
        self.assertEqual(len(s.ready),2,s.booking_errors)
        self.assertEqual(s.remote[0].data["rows"][0]["approval"]["received"],"2026-12-31")
        self.assertEqual(shared.received_on("2024-02-01"),"2024-02-29")
        self.assertEqual(shared.received_on("2026-11-27"),"2026-11-30")
        # Production creates active cards. Demo normally marks new cards test-only.
        s.remote[0].data["cards"][-1].update(active=True,test_only=False)
        with TemporaryDirectory() as root:
            out=quick.export_ready(s,Path(root))
            self.assertEqual(len(list(out.glob("*.TXT"))),2)
            self.assertFalse(s.ready)

    def test_batch(self):
        from tempfile import TemporaryDirectory
        from invoice_import.review import Review
        from hashlib import sha256
        with TemporaryDirectory() as temp:
            root=Path(temp)
            client,firm=self.fixture().remote
            original=client.data["rows"][0]["fields"]["fields"]
            client.data["rows"]=[]
            client.invoice=lambda *a:None
            client.events=lambda *a:None
            files={}
            for i in range(2):
                path=root/f"{i}.pdf"
                data=document(f"Faktura VAT {i+1}/11/2026","Data wystawienia 27-11-2026",True)
                path.write_bytes(data)
                files[path.name]=dict(documents=[dict(output=path.name,pages=[1],digest=sha256(data).hexdigest())])
            batch=dict(files=files,scope=dict(selected=True,owner=firm["nip"],sources={p:files[p]["documents"][0]["digest"] for p in files}))
            s=Review(root,batch,"2026","test")
            s.history_keys=set()
            s.remote=client,firm
            s.register=[]
            s.matches=quick.match_rows(s,[])
            s.recognize=lambda i:dict(status="ok",fields=dict(original,number=f"{i+1}/11/2026",gross="1.00" if i else original["gross"]),issueCheck=dict(confirmed=True))
            self.assertEqual(quick.recognize(s,[0,1],auto_sync=True),(2,"ok"))
            self.assertEqual(set(s.ready),{0},s.last_run)
            self.assertEqual(s.last_run["anomalies"],1)
            self.assertEqual(len(client.data["rows"]),1)
            self.assertEqual(shared.state(client.data["rows"][0]),"ready")

    def test_anomaly_screen(self):
        import os
        os.environ["QT_QPA_PLATFORM"]="offscreen"
        from PySide6.QtWidgets import QApplication
        from invoice_import.window import Window
        app=QApplication.instance() or QApplication([])
        for lang in ("UA","PL"):
            host=Window(lang)
            data=self.fixture()
            data.remote[0].email="test@example.invalid"
            data.remote[0].profile["export"]=True
            host.cloud=data.remote
            data.ready={0:("ready",2)}
            data.scope={"selected":True}
            data.work=Path("demo")
            for r in data.rows:
                r.update(name="example.pdf",pages=[1],direction="sale",status="review",issues=[],illustration=[],postings=[])
            host.session=data
            host.queue.blockSignals(True)
            host.filter.setCurrentIndex(host.filter.findData("anomalies"))
            host.refresh()
            self.assertEqual(host.visible,[1])
            self.assertFalse(host.export_batch.isHidden())
            host.session=None
            host.close()
            app.processEvents()

    def test_contract_ocr_and_multipage(self):
        from invoice_import import gemini
        import json
        fields=self.fixture().rows[1]["fields"]
        for key in (*gemini.TRADE,*gemini.EXTRA):
            fields.setdefault(key,"")
        for key in gemini.ITEM_COLUMNS:
            fields["items"][0].setdefault(key,"")
        fields["items"][0]["rate"]="23%"
        fields["vatGroups"][0]["rate"]="23%"
        fields["number"]="38/11/2026"
        fields["issue"]="2026-11-27"
        result=gemini.parse_details(json.dumps(fields),legacy=False)
        self.assertEqual(result["items"][0]["rate"],"23")
        scan=document("Faktura VAT 38/11/2026","Data wystawienia 27-11-2026",True)
        verified=recheck.check_issue(scan,dict(status="ok",fields=result))
        self.assertEqual(verified["fields"]["ocrReview"],[])
        wrong=recheck.check_issue(scan,dict(status="ok",fields=dict(result,issue="2026-11-28")))
        self.assertIn("issue",wrong["fields"]["ocrReview"])
        continuation=intake.fields("Przyczyna korekty: zmiana ceny")
        self.assertEqual(intake.split([dict(kind="correction",issues=[]),continuation,dict(kind="invoice",issues=[])]),[[1,2],[3]])

    def test_printed_dates(self):
        session=self.fixture()
        row=session.rows[0]
        for raw in ("23-11-2026","23.11.2026","2026-11-23"):
            f=quick.merge(row,dict(fields=dict(row["fields"],operation=raw,due="")))
            self.assertEqual(f["operation"],"2026-11-23")
            self.assertEqual(f["due"],"")
        bad=quick.merge(row,dict(fields=dict(row["fields"],operation="31-11-2026",due="not a date")))
        self.assertTrue({"operation","due"}<=set(bad["ocrReview"]))

    def test_errors(self):
        s=self.fixture()
        f=s.rows[0]["fields"]
        for change in ({"gross":"100.00"},{"currency":"EUR"},{"ocrReview":["issue"]},{"seller":s.owner}):
            self.assertFalse(quick.can_auto_accept(s,0,dict(f,**change),issue_check={"confirmed":True})[0])
        s.remote[0].data["rows"][0]["revision"]+=1
        s.rows[1]["fields"]["buyerStreet"]=""
        quick.approve_saved(s,[0,1])
        self.assertEqual(len(s.booking_errors),2)
        self.assertFalse(s.ready)

if __name__=="__main__":
    unittest.main()
