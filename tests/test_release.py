"""New 1.0 regressions only. Offline, synthetic."""
import unittest
from unittest.mock import patch
import tempfile
from pathlib import Path
import json
from invoice_import import storage, quick, shared, preferences, gemini, intake, sync
from invoice_import.demo import Demo
from invoice_import.cloud import Client


class Release(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.root=storage.initialize(self.base/"Folder")
        self.c=Demo()
        self.f=self.c.firm
        self.c.sources=lambda f:(dict(year="2026",nip=f["nip"],accounts=self.c.data["accounts"]),{})
        self.c.scoped=lambda *args:[]

    def scan(self,pages):
        source=self.base/"input.pdf"
        with intake.pdf.open() as pdf:
            for body in pages:
                pdf.new_page().insert_text((70,70),body,fontsize=15)
            pdf.save(source)
        session=quick.prepare([source],self.c,self.f,"a",root=self.root)
        self.addCleanup(session.lock.unlock)
        return session

    def test_types_and_resume(self):
        head="\nSprzedawca NIP: 0000000017\nNabywca NIP: 0000000023\nData wystawienia: 10.12.2026"
        s=self.scan(["Faktura zaliczkowa nr Z1"+head,"Korekta nr K2"+head,"Faktura nr A3"+head,
                     "Pro forma nr P4\nStrona 1/2","Strona 2/2"])
        self.assertEqual(len(s.rows),4)
        for key in ("advance","correction","sale","proforma"):
            self.assertEqual(len(list(self.root.rglob(storage.FOLDERS[key]+"/*.pdf"))),1,key)
        with self.assertRaisesRegex(ValueError,"managed"):
            storage.begin(self.root,self.f,[s.work/s.rows[0]["output"]],None)
        s.lock.unlock()
        copy=quick.prepare([],self.c,self.f,"b",root=self.root,resume=s.work.parent)
        self.assertEqual(copy.rows[-1]["pages"],[4,5])
        self.assertEqual(copy.data(2),s.data(2))

    def test_register(self):
        keys={("0000000023","2026","FV/1")}
        storage.csv_history(self.root,self.f,keys)
        self.assertEqual(storage.csv_history(self.root,self.f)[0],keys)
        self.assertFalse(storage.csv_history(self.root,dict(self.f,year=2025))[0])

    def test_scope_and_ksef(self):
        s=self.scan(["Faktura nr ABC\nSprzedawca: 0000000023\nNabywca: 0000000046"])
        self.assertEqual(s.matches[0],"foreign_firm")
        self.assertFalse(quick.recognize(s,[0])[0])
        self.assertEqual(sync.synchronize(s,self.c,self.f)["local"],1)
        self.assertTrue(list((self.root/"Inne firmy").glob("*.pdf")))
        s.rows[0].update(source=[],fields=dict(buyer=self.f["nip"],ksef="0000000023-20261201-123456789012-DA"))
        other=dict(digest="0"*64,seller_nip="",issued="",number="",ksef=s.rows[0]["fields"]["ksef"])
        self.assertEqual(quick.match_rows(s,[other])[0],"duplicate_candidate")

    def test_meter(self):
        with patch.object(preferences,"HOME",self.base):
            preferences.config().setValue("cents",3)
            token=preferences.reserve(26000)
            self.assertRaises(ValueError,preferences.reserve,5000)
            preferences.settle(token,1200)
            self.assertEqual(preferences.usage(),(1200,30000))

    def test_person_sale(self):
        row=self.c.data["rows"][1]
        card=dict(name="Anna Testowa",street="Test",house="3",city="Testowo",postalCode="00-001",unit="")
        choice=dict(confirmed=True,party=None,card=card,operation="2026-12-10",due="2026-12-20",
                    payment="transfer",vatAccount="221-1",split=[dict(account="702-2",amount="750.00")])
        a=shared.approval(self.f,self.c.data["accounts"],[],row,choice)
        self.assertEqual(a["postings"][-1]["account"],"201-3-1-K")
        self.assertNotIn("nip",a["card"])

    def test_gemini_ocr(self):
        s=self.scan(["Faktura nr ABC\nData wystawienia: 10.12.2026\nSprzedawca NIP: 0000000023\nNabywca NIP: 0000000017\nNetto 100.00\nVAT 23.00\nBrutto 123.00"])
        money=dict(rate="23",net="100.00",vat="23.00",gross="123.00")
        answer=dict.fromkeys(gemini.details_schema()["required"],"")
        answer.update(kind="invoice",number="ABC",issue="10.12.2026",operation="2026-12-10",payment="transfer",
                      sellerNip="0000000023",buyerNip=self.f["nip"],sellerName="Firma",currency="PLN",
                      sellerCountry="PL",buyerCountry="PL",reverseCharge="no",foreignVat="no",
                      net="100.00",vat="23.00",gross="123.00",vatGroups=[money],
                      items=[dict(money,description="Najem",supply="service",quantity="1",unit="szt",unitPrice="100",category="rent")])
        calls=[]
        def send(payload):
            calls.append(1)
            if len(calls)==1:
                raise OSError("HTTP 429")
            return dict(usageMetadata=dict(promptTokenCount=1000,totalTokenCount=2000),
                        candidates=[dict(finishReason="STOP",content=dict(parts=[dict(text=json.dumps(answer))]))])
        with patch("time.sleep"):
            result=s.recognize(0,send=send)
        self.assertEqual(len(calls),2)
        f=quick.merge(s.rows[0],result)
        self.assertEqual(f["sellerName"],"Firma")
        self.assertEqual(f["issue"],"2026-12-10")
        self.assertTrue(any(f["ocrEvidence"].values()))
        s.update(0,f,"recognize")
        self.assertTrue(s.path.exists())
        self.assertEqual(result["micro_usd"],2800)

    def test_live_meter_with_fake_https(self):
        # Exercise the production adapter without reading any credential or contacting Google.
        attempts=[]
        class Connection:
            status=200
            def __init__(self,*args,**kwargs): pass
            def close(self): pass
            def request(self,method,endpoint,body,headers):
                self.endpoint=endpoint
                attempts.append(endpoint)
            def getresponse(self): return self
            def read(self):
                if self.endpoint.endswith(":countTokens"):
                    return b'{"totalTokens":100}'
                return b'{"usageMetadata":{"promptTokenCount":100,"totalTokenCount":200},"candidates":[{"finishReason":"MAX_TOKENS"}]}'
        with patch.object(preferences,"HOME",self.base), patch.object(preferences,"key",return_value="fake"), patch("http.client.HTTPSConnection",Connection):
            path=self.base/"test.sqlite"
            payload=dict(contents=[],generationConfig=dict(maxOutputTokens=8192))
            for _ in range(6):
                result=gemini._attempt(path,"details_pdf",b"fixture",payload,json.loads,gemini._request)
                self.assertEqual(result["status"],"too_long")
            self.assertEqual(preferences.usage()[0],1680)
            self.assertEqual(len(attempts),12)
            preferences.config().setValue("cents",0)
            self.assertRaises(ValueError,gemini._attempt,path,"details_pdf",b"fixture",payload,json.loads,gemini._request)
            self.assertEqual(len(attempts),12)

    def test_cloud_routes(self):
        c=Client()
        calls=[]
        def fake(url,body=None):
            calls.append(url)
            return [{"details":{}}] if "/accounts?" in url else []
        c.call=fake
        c.workspace(self.f)
        c.approve(self.f,self.c.data["rows"][0],{})
        c.issue(self.f,[])
        self.assertIn("/rest/v1/rpc/approve_invoice",calls)
        self.assertIn("/rest/v1/rpc/issue_batch",calls)
        self.assertTrue(any("contractor_ids?" in p for p in calls))
        self.assertFalse(any("test_ids" in p for p in calls))

    def test_immutable(self):
        p=self.root/"file.pdf"
        storage.publish(p,b"first")
        self.assertRaises(ValueError,storage.publish,p,b"second")
        self.assertEqual(p.read_bytes(),b"first")


if __name__=="__main__":
    unittest.main()
