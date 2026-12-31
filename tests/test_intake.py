from hashlib import sha256
from pathlib import Path
import tempfile
import unittest

import pymupdf as pdf

from invoice_import.intake import scan_folder
from test_core import A, B, C


def sample(number, seller=B, buyer=A, part="1/1", kind="Faktura VAT"):
    return (f"{kind} nr: {number}\nSprzedawca NIP: {seller}\nNabywca NIP: {buyer}\n"
            f"Data wystawienia: 2026-03-01\nNetto: 100.00 PLN\nVAT 23%: 23.00 PLN\n"
            f"Brutto: 123.00 PLN\nStrona {part}")


def packet(texts, raster=False):
    with pdf.open() as src:
        for text in texts:
            page = src.new_page()
            page.insert_text((50, 90), text, fontsize=21, lineheight=1.6)
        if not raster:
            return src.tobytes()
        with pdf.open() as out:
            for page in src:
                dest = out.new_page()
                dest.insert_image(dest.rect, stream=page.get_pixmap(dpi=180).tobytes("png"))
            return out.tobytes()


class Intake(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)/"in"
        self.folder.mkdir()
        self.work = self.folder.parent/"work"
        self.path = self.folder/"batch.pdf"

    def run_batch(self, **kw):
        return scan_folder(self.folder, self.work, A, **kw)["files"]["batch.pdf"]

    def test_resume_30_pages(self):
        texts = []
        for i in range(25):
            count = 2 if i % 5 == 0 else 1
            for n in range(1, count+1):
                texts.append(sample(f"FV/{i}", part=f"{n}/{count}"))
        raw = packet(texts)
        self.path.write_bytes(raw)

        def stop(name, page):
            if page == 13:
                raise InterruptedError

        with self.assertRaises(InterruptedError):
            self.run_batch(progress=stop)
        done = []
        record = self.run_batch(progress=lambda name, page: done.append(page))
        self.assertEqual(done, list(range(14, 31)))
        docs = record["documents"]
        self.assertEqual(len(docs), 25)
        self.assertEqual([i for d in docs for i in d["pages"]], list(range(1, 31)))
        for i, d in enumerate(docs):
            self.assertEqual((d["fields"]["number"], d["route"]), (f"fv/{i}", "purchase"))
            output = self.work/d["output"]
            self.assertEqual(sha256(output.read_bytes()).hexdigest(), d["digest"])
            with pdf.open(output) as pages:
                self.assertEqual(len(pages), len(d["pages"]))
                for page, index in zip(pages, d["pages"]):
                    self.assertEqual(page.get_text().strip(), texts[index-1])
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(self.run_batch(), record)
        self.path.write_bytes(packet(["changed"]))
        with self.assertRaises(ValueError):
            self.run_batch()

    def test_routes_and_missing_pages(self):
        self.path.write_bytes(packet([sample("1", A, B), sample("2", A, B, kind="Faktura zaliczkowa"),
                                      sample("3", kind="Korekta"), "Wyciag bankowy", "Other",
                                      sample("4", B, C), sample("5", part="1/2"), sample("6")]))
        docs = self.run_batch()["documents"]
        self.assertEqual([d["route"] for d in docs],
                         ["sale", "sale", "correction", "statement", "other", "review", "review", "purchase"])

    def test_advance_purchase(self):
        self.path.write_bytes(packet([sample("z",kind="Faktura zaliczkowa")]))
        row=self.run_batch()["documents"][0]
        self.assertEqual((row["route"],row["fields"]["kind"]),("purchase","advance"))

    def test_mixed_packet_proforma(self):
        pages = [sample("Z1",A,B,kind="Faktura VAT zaliczkowa"),
                 sample("K1",A,B,kind="Faktura korygujaca"),
                 sample("S1",A,B,kind="Faktura sprzedazowa"),
                 sample("PF1",A,B,"1/2","Faktura pro forma"),"Strona 2/2",
                 sample("Z2",kind="Faktura zaliczkowa")]
        raw = packet(pages)
        self.path.write_bytes(raw)
        docs = self.run_batch()["documents"]
        self.assertEqual([d["route"] for d in docs],["sale","correction","sale","proforma","purchase"])
        self.assertEqual([d["fields"]["kind"] for d in docs],["advance","correction","invoice","proforma","advance"])
        self.assertEqual(docs[3]["fields"]["number"],"pf1")
        for doc in docs:
            path = self.work/doc["output"]
            self.assertEqual(path.parent.name,doc["route"])
            with pdf.open(path) as output:
                self.assertEqual([page.get_text().strip() for page in output],[pages[i-1] for i in doc["pages"]])
        self.assertEqual(self.run_batch()["documents"],docs)
        self.assertEqual(self.path.read_bytes(),raw)

    def test_proforma_titles_references_and_uncertain_split(self):
        from invoice_import.intake import fields
        for title in ("FAKTURA PROFORMA","Pro forma","Pro-forma invoice","Faktura VAT Pro Forma"):
            self.assertEqual(fields(title+" nr: PF/1")["kind"],"proforma")
        self.assertEqual(fields(sample("S")+"\nDo proformy PF1")["kind"],"invoice")
        self.path.write_bytes(packet(["Pro forma nr A","Faktura VAT nr B\nProforma nr C",
                                      "Proforma nr D\nStrona 1/2"]))
        docs = self.run_batch()["documents"]
        self.assertEqual([d["route"] for d in docs],["proforma","review","review"])
        self.assertIn("multiple_documents",docs[1]["issues"])

    def test_mixed_and_invalid(self):
        self.path.write_bytes(packet([sample("1"), sample("2")]))
        (self.folder/"copy.pdf").write_bytes(self.path.read_bytes())
        (self.folder/"broken.pdf").write_bytes(b"broken")
        data = scan_folder(self.folder, self.work, A)["files"]
        self.assertEqual(data["broken.pdf"]["error"], "unreadable")
        self.assertEqual([d["route"] for d in data["copy.pdf"]["documents"]], ["duplicate"]*2)

    def test_local_ocr(self):
        self.path.write_bytes(packet([sample("123")], raster=True))
        record = self.run_batch()
        self.assertEqual(record["pages"][0]["method"], "ocr")
        self.assertEqual(record["documents"][0]["route"], "purchase", record["pages"])

    def test_ocr_failure(self):
        def fail(_):
            raise TimeoutError
        self.path.write_bytes(packet([""], raster=True))
        result = self.run_batch(ocr=fail)
        self.assertEqual(result["documents"][0]["route"], "review")

    def test_scanned_again_and_manual_split(self):
        self.path.write_bytes(packet([sample("1"), sample("1"), sample("2", part="1/2"),
                                      sample("3", part="2/2")]))
        docs = self.run_batch(starts={"batch.pdf": [1, 2, 3, 4]})["documents"]
        self.assertIn("duplicate_candidate", docs[1]["issues"])
        self.assertEqual([d["route"] for d in docs[2:]], ["review", "review"])
        (self.work/docs[0]["output"]).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.run_batch()

    def test_adapter_failures_and_limit_offline(self):
        from invoice_import.gemini import benchmark, parse

        def timeout(payload):
            raise TimeoutError

        ledger = self.folder.parent/"attempts.sqlite"
        result = benchmark(ledger, "ocr", "test", send=timeout)
        self.assertEqual(result["status"], "timeout")
        for _ in range(4):
            self.assertEqual(benchmark(ledger, "ocr", "test", send=lambda p: {})["status"], "review")
        with self.assertRaises(ValueError):
            benchmark(ledger, "ocr", "test", send=timeout)
        for text in ('{"number":"a","number":"b"}', '{}', '[]'):
            with self.assertRaises(ValueError):
                parse(text)
