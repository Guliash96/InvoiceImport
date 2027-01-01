"""Offline batch, segmentation and click-to-export checks for 1.1.4."""
import json
import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"]="offscreen"
import pymupdf as pdf
from PySide6.QtWidgets import QApplication
from invoice_import import gemini, quick, segment, storage, preferences
from invoice_import.check11 import Stub
from invoice_import.demo import Demo
from invoice_import.window import Window


def candidate(groups):
    rows=[dict(status="complete",pages=g,number="",issue="",seller="",buyer="") for g in groups]
    return dict(finishReason="STOP",content=dict(parts=[dict(text=json.dumps(rows))]))


class Fake(Demo):
    def __init__(self):
        super().__init__()
        self.fields=self.data["rows"][0]["fields"]["fields"]
        self.fields.update(sellerName="Biuro Demo",operation=self.fields["issue"],payment="transfer")
        self.data["rows"]=[]
        self.data["ids"]=[dict(contractor_id=self.data["cards"][0]["id"],txt_id=700000001)]
        self.profile=dict(approve=True,export=True)
        self.calls=0

    def sources(self,firm):return None
    def scoped(self,*args):return []
    def workspace_rpc(self):return self.profile
    def events(self,*args):pass
    def invoice(self,*args):return None
    def edge(self,action,**kw):
        assert action=="segment"
        self.calls+=1
        return dict(candidate=candidate([[1,2],[3],[4,5,6]]))


class Batch(unittest.TestCase):
    def test_partition(self):
        for bad in ([[1],[3]],[[1,2],[2,3]],[[1,3,2]],[[True,2,3]],[],[[1],[2]]):
            with self.assertRaises(ValueError):segment.parse(candidate(bad),3)
        self.assertEqual(len(segment.parse(candidate([[1,2],[3]]),3)),2)

    def test_windows(self):
        replies=iter([[[1],[2,3]],[[1,2,3],[4]]])
        api=SimpleNamespace(edge=lambda *a,**k:dict(candidate=candidate(next(replies))))
        with patch.object(segment,"packet",side_effect=[(b"a",3),(b"b",4)]):
            parts=segment.divide(range(5),api,dict(id=1))
        self.assertEqual([r["pages"] for r in parts],[[1],[2,3,4],[5]])

    def test_contradiction(self):
        row=dict(pages=[1],source=["pagination"])
        segment.confirm(row,dict(pages=[1],status="complete"),[dict(part=[1,2])])
        self.assertIn("pagination",row["source"])
        hint=dict(number="X",status="complete",issue="2026-01-01",buyer="",seller="")
        for dates,expected in [([],True),(["2026-01-02"],False)]:
            check=dict(local=dates,ambiguous=False,confirmed=False)
            segment.compare(hint,dict(number="X",issue=hint["issue"],ocrReview=["issue"]),check)
            self.assertEqual(check["confirmed"],expected)
        fields=dict(number="X",issue="2026-01-02",ocrReview=[])
        segment.compare(hint,fields,dict(confirmed=True,local=[fields["issue"]],ambiguous=False))
        self.assertEqual(fields["ocrReview"],[])
        self.assertEqual(gemini.normalize_number("1 234,56"),"1234.56")
        self.assertEqual(gemini.normalize_number("12 34,56"),"12 34,56")

    def test_ui_batch(self):
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp, patch.object(preferences,"HOME",Path(tmp)/"settings"):
            root=storage.initialize(Path(tmp)/"root")
            src=Path(tmp)/"mixed.pdf"
            with pdf.open() as doc:
                for i in range(6):doc.new_page().insert_text((60,60),"TEST "+str(i))
                doc.save(src)
            api=Fake()
            api.profile=Stub().profile
            api.profile.update(automatic=True,configured=True)
            api.email="stub@example.invalid"
            host=Window("UA")
            host.root=root
            host.actor.setText("test")
            host.cloud=api,api.firm
            host.run=lambda fn,done:done(fn())
            def read(session,i):
                f=deepcopy(api.fields)
                if i==2:f.update(number="OTHER",buyer="0000000046")
                return dict(fields=f,issueCheck=dict(confirmed=True),status="ok")
            with patch("invoice_import.review.Review.recognize",read):
                host.check_pdfs([src])
            self.assertIn("Готові до TXT: 1",host.banner.text())
            self.assertIn("Інші фірми: 1",host.banner.text())
            self.assertIn("Дублі або вже збережені: 1",host.banner.text())
            self.assertFalse(host.export_batch.isHidden())
            self.assertEqual(len(host.visible),0)  # only real problems stay
            self.assertFalse(api.data["batches"])
            self.assertFalse(list(root.rglob("*.TXT")))
            host.export_batch.click()
            self.assertEqual(len(api.data["batches"]),1)
            self.assertTrue(host.export_batch.isHidden())
            host.session.lock.unlock()
            host.deleteLater()

    def test_batch(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            home=Path(tmp)
            root=storage.initialize(home/"test")
            source=home/"batch.pdf"
            with pdf.open() as doc:
                for i in range(6):doc.new_page().insert_text((60,60),"TEST "+str(i))
                doc.save(source)
            api=Fake()
            session=quick.prepare([source],api,api.firm,"test",root=root,segment_pdf=True)
            self.assertEqual([r["pages"] for r in session.rows],[[1,2],[3],[4,5,6]])
            def recognize(i):
                fields=deepcopy(api.fields)
                if i==2:fields.update(number="OTHER",buyer="0000000046")
                return dict(fields=fields,issueCheck=dict(confirmed=True),status="ok")
            session.recognize=recognize
            quick.recognize(session,range(3),auto_sync=True)
            self.assertEqual(set(session.ready),{0},(session.check_errors,session.booking_errors))
            self.assertEqual(len(api.data["rows"]),1)
            self.assertFalse(list(root.rglob("*.TXT")))
            self.assertFalse(api.data["batches"])
            reasons=[r["reason"] for r in storage.alerts(root,api.firm)]
            self.assertEqual(reasons,["registered","foreign_firm"])
            app=QApplication.instance() or QApplication([])
            with patch.object(preferences,"HOME",home/"settings"):
                host=Window("UA")
                host.root=root
                stub=Stub()
                host.cloud=stub,api.firm
                host.workspace()
                q=host.queue_page
                while q.worker:app.processEvents()
                q.tabs.setCurrentIndex(q.skipped_index)
                self.assertEqual(q.skipped.rowCount(),2)
                with patch("invoice_import.queue_ui.open_pdf") as show:
                    q.preview_skipped()
                    show.assert_called_once()
                q.timer.stop()
                host.session=session
                self.assertIn("Дублі",host.batch_notice(session))
                host.run=lambda fn,done:fn()
                host.stash=lambda:None
                host.export_batch.click()
                self.assertEqual(len(list(root.rglob("zakup.TXT"))),1)
                self.assertEqual(len(api.data["batches"]),1)
                host.deleteLater()
            session.lock.unlock()
            quick.prepare([],api,api.firm,"test",root=root,resume=session.work.parent,segment_pdf=True)
            self.assertEqual(api.calls,1)


if __name__=="__main__":
    unittest.main()
