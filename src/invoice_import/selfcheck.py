"""Offline installed-app smoke test. No production settings, credentials or cloud."""
from pathlib import Path
from tempfile import mkdtemp
import traceback
import time
import json

from PySide6.QtCore import QTimer
from PySide6 import QtWidgets as W
from . import preferences,storage,quick,shared,intake
from .domain import require
from .demo import Demo
from .window import Window
from .booking_ui import Edit,Booking


def run(app):
    home=Path(mkdtemp(prefix="InvoiceImport-check-",dir=Path.cwd()))
    preferences.HOME=home/"Settings"
    try:
        verify(app,home)
        (home/"PASS").write_text("PDF OCR UI TXT",encoding="ascii")
    except Exception:
        (home/"FAIL").write_text(traceback.format_exc(),encoding="utf-8")
        return


def verify(app,home):
    from PySide6.QtGui import QFontDatabase,QFont
    if app.platformName()=="offscreen":
        for name in ("segoeui","seguisb","segoeuib"):
            QFontDatabase.addApplicationFont("C:/Windows/Fonts/"+name+".ttf")
        app.setFont(QFont("Segoe UI",10))
    window=Window("PL")
    def unexpected(msg):
        raise AssertionError(msg)
    window.warn=unexpected
    def select():
        dlg=app.activeModalWidget()
        dlg.findChildren(W.QLineEdit)[0].setText(str(home/"Documents"))
        dlg.findChildren(W.QPushButton)[-1].click()
    QTimer.singleShot(100,select)
    require(preferences.setup(window) and window.root.is_dir(),"settings")
    require(preferences.config().value("root")==str(window.root),"root")
    client=Demo()
    firm=client.firm
    firm["name"]="Atelier"
    client.firms=[firm]
    data=client.data
    data["ids"]=[dict(contractor_id=data["cards"][0]["id"],txt_id=12345678)]
    client.sources=lambda f:(dict(year="2026",nip=firm["nip"],accounts=data["accounts"]),{})
    client.scoped=lambda *args:[]
    from .company_ui import Companies
    login=Companies(window)
    require(login.password.echoMode()==W.QLineEdit.Password,"login")
    login.close()
    source=home/"source.pdf"
    with intake.pdf.open() as pdf:
        page=pdf.new_page()
        page.insert_text((55,75),"Faktura nr FV/12/001\nData wystawienia: 10.12.2026\nSprzedawca NIP: 0000000023\nNabywca NIP: 0000000017\nNetto 1600.00\nVAT 368.00\nBrutto 1968.00",fontsize=19)
        pdf.save(source)
        require("Faktura" in intake.tesseract(intake.image(page),tsv=True),"ocr")
    raw=source.read_bytes()
    session=quick.prepare([source],client,firm,"operator",root=window.root)
    require(source.read_bytes()==raw and len(session.rows)==1 and session.data(0),"source")
    digest=session.rows[0]["digest"]
    require(storage.lookup(window.root,firm,digest).is_file(),"index")
    window.cloud=client,firm
    window.actor.setText("operator")
    window.session=session
    window.filter.setCurrentIndex(1)
    window.refresh()
    window.resize(1920,1080)
    window.show()
    app.processEvents()
    # Exercise the actual save action and its asynchronous sync to an in-memory client.
    before=data["rows"].pop(0)
    client.invoice=lambda *args:None
    session.update(0,before["fields"]["fields"],"recognize")
    window.index=None
    window.refresh()
    window.check.setChecked(True)
    window.save()
    wait(app,window)
    require(session.rows[0].get("sync",{}).get("revision")==1,"sync")
    row=data["rows"][-1]
    client.scoped=lambda *args:[row]
    require(row["digest"]==digest,"saved digest")
    window.grab().scaledToWidth(1280).save(str(home/"review.png"))
    window.workspace()
    page=window.queue_page
    wait(app,page)
    require(page.data and len(page.visible)==3,"queue")
    for lang,width,height in (("PL",1920,1080),("UA",2560,1440)):
        if lang!=window.language:
            page.reject()
            wait(app,window)
            window.toggle()
            window.workspace()
            page=window.queue_page
            wait(app,page)
        window.resize(width,height)
        app.processEvents()
        require(window.width()==width and window.height()==height,"layout")
        window.grab().scaledToWidth(1280).save(str(home/(lang+".png")))
        dlg=Edit(page,row)
        dlg.resize(width-100,height-110)
        dlg.show()
        app.processEvents()
        dlg.pdf.draw()
        require(not dlg.pdf.image.pixmap().isNull(),"PDF not rendered")
        dlg.grab().scaledToWidth(1280).save(str(home/(lang+"-edit.png")))
        dlg.save()
        require(dlg.result_row["fields"]["number"]==row["fields"]["fields"]["number"],"edit")
        dlg.close()
    dlg=Booking(page,row)
    dlg.show()
    app.processEvents()
    dlg.pdf.draw()
    for entry in dlg.dates.values():
        entry.setText("2026-12-10")
    dlg.confirm.setChecked(True)
    dlg.validate()
    require(hasattr(dlg,"choice"),dlg.preview.text())
    dlg.grab().scaledToWidth(1280).save(str(home/"booking.png"))
    dlg.close()
    card=data["cards"][0]
    choice=dict(confirmed=True,party=card["id"],card=shared.address(card),
                operation="2026-12-10",received="2026-12-11",due="2026-12-20",
                payment="transfer",vatAccount="221-2",
                split=[dict(account="403-10",amount="1000.00"),dict(account="402-1",amount="600.00")])
    result=shared.approval(firm,data["accounts"],data["cards"],row,choice)
    client.approve(firm,row,result)
    snap=client.workspace(firm)
    path=shared.export(client,firm,snap,[snap["rows"][-1]],storage.exports(window.root,firm,[row]))
    txt=(path/"zakup.TXT").read_bytes()
    require(b"id=12345678\r\n" in txt and b"TEST" not in txt and b"konto=202-3-1-K" in txt,"format")
    require(json.loads((path/"batch.json").read_bytes())["test"] is False,"manifest")
    page.timer.stop()
    window.close()


def wait(app,widget):
    end=time.monotonic()+15
    while widget.worker and time.monotonic()<end:
        app.processEvents()
        time.sleep(.01)
    require(not widget.worker,"worker")
    app.processEvents()
