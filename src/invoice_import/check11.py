"""Offline release checks for 1.1 only. No account, document or key from the workstation."""
from pathlib import Path
from tempfile import mkdtemp
import sys
import time
import traceback
import zipfile
import xml.etree.ElementTree as ET
from PySide6.QtCore import Qt
from . import preferences
from .cloud import Client
from .company_ui import Companies
from .window import Window
from .management import excel


class Stub(Client):
    def __init__(self):
        super().__init__()
        self.role="admin"
        self.email="admin@example.invalid"
        self.firms=[dict(id="f",year=2026,nip="0000000017",name="Studio 11")]
        self.profile=dict(role=self.role,uid="a",configured=False,ai=True,automatic=False,export=True,approve=True,
            budget=dict(percent=95,remaining=1000000,orgLeft=1250000,orgLimit=25000000,forecast=24500000),
            model="gemini-3.5-flash-lite",retries=2,monthly=25000000,
            users=[dict(uid="a",email=self.email,role="admin",active=True,ai=True,firms=[]),
                   dict(uid="b",email="test@example.invalid",role="accountant",active=True,ai=False,firms=["f"])])
        self.requests=[]

    def workspace(self,company):
        return dict(rows=[],accounts=[],cards=[],ids=[],batches=[],events=[])

    def workspace_rpc(self,op="profile",**args):
        self.requests.append((op,args))
        if op=="analytics":
            row=dict(invoices=2,pages=3,pdfs=1,inputs=380,outputs=120,spent=414,errors=1,calls=3,retries=1)
            return dict(budget=self.profile["budget"],rows=[dict(row,day=None),dict(row,day="2026-12-31")])
        return self.profile

    def logout(self):
        self.token=""
        Client.__init__(self)


def run(app):
    home=Path(mkdtemp(prefix="InvoiceImport-11-",dir=Path.cwd()))
    preferences.HOME=home/"Settings"
    def ready(widget):
        end=time.monotonic()+8
        while getattr(widget,"worker",None):
            app.processEvents()
            if time.monotonic()>end:
                raise TimeoutError("UI")
        app.processEvents()
    try:
        import os
        from PySide6.QtGui import QFontDatabase,QFont
        font=Path(os.environ["SystemRoot"])/"Fonts"/"segoeui.ttf"
        QFontDatabase.addApplicationFont(str(font))
        app.setFont(QFont("Segoe UI",10))
        problems=[]
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.warning=lambda *args:problems.append("UI warning")
        assert preferences.protect(preferences.protect(b"test"),True)==b"test"
        def record(*args):
            problems.append("".join(traceback.format_exception(*args)))
        sys.excepthook=record
        for language in ("PL","UA"):
            host=Window(language)
            host.root=home
            host.show()
            login=Companies(host)
            assert not login.client.token
            login.email.setText("admin@example.invalid")
            login.password.setText("test-11-Ł-ї")
            login.remember.setChecked(True)
            login.client=Stub()
            login.client.login=lambda *args:login.client.firms
            login.sign(False)
            ready(login)
            assert preferences.credentials()==("admin@example.invalid","test-11-Ł-ї")
            assert b"example.invalid" not in (preferences.HOME/"login.dpapi").read_bytes()
            again=Companies(host)
            assert not again.client.token and again.remember.isChecked()
            assert again.password.text()=="test-11-Ł-ї" and again.email.text()==login.email.text()
            again.eye.pressed.emit()
            assert again.password.echoMode()==again.password.EchoMode.Normal
            again.eye.released.emit()
            assert again.password.echoMode()==again.password.EchoMode.Password
            client=login.client
            host.cloud=client,client.firms[0]
            host.summary()
            host.workspace()
            q=host.queue_page
            ready(q)
            for w,h in ((1920,1080),(2560,1440)):
                host.resize(w,h)
                for name,index in (("admin",q.analytics_index+1),("analytics",q.analytics_index)):
                    q.tabs.setCurrentIndex(index)
                    ready(q)
                    if name=="admin":
                        q.admin.users.setCurrentIndex(1)
                        assert q.admin.firms.item(0).checkState()==Qt.Checked
                        q.admin.save_user()
                        ready(q)
                        assert client.requests[-1][1]["firms"]==["f"]
                    else:
                        v=q.analytics
                        assert v.data[0][1]["total"]==500 and v.data[0][1]["per_page"]==0.000138
                        v.chart.setCurrentIndex(1)
                        path=home/("usage-"+language+".xlsx")
                        excel(path,v.headers,v.rows,v.extra)
                        with zipfile.ZipFile(path) as book:
                            assert not book.testzip()
                            data=ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
                            assert data.find(".//{*}c[@r='H2']/{*}v").text=="500"
                    app.processEvents()
                    assert host.width()==w and host.height()==h and q.tabs.currentWidget().isVisible()
                    assert host.grab().save(str(home/f"{language}-{name}-{w}.png"))
                    if not getattr(sys,"frozen",False) and language=="UA":
                        host.grab().scaledToWidth(980,Qt.SmoothTransformation).save(str(home.parent/f"preview-{name}-{w}.png"))
                    assert not problems,problems
            q.sign_out()
            app.processEvents()
            assert host.cloud is None and not client.profile and not client.firms and not host.account.text()
            assert preferences.credentials()[1]
            again.forget.click()
            assert preferences.credentials()==("","")
            host.close()
        assert not problems,problems
        (home/"PASS").write_text("1.1 login DPAPI logout roles analytics Excel PL UA FHD QHD",encoding="utf-8")
    except Exception:
        (home/"FAIL").write_text(traceback.format_exc()+"\n"+"\n".join(problems),encoding="utf-8")
        raise

