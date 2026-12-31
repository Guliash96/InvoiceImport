"""Local-only invoice preview. Match the bytes of a split PDF, never its file name."""
from hashlib import sha256
from pathlib import Path

import pymupdf as pdf
from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap

from .domain import require


def verified_file(path,digest):
    path = Path(path)
    require(path.is_file() and path.stat().st_size<=64*1024*1024,"no_pdf")
    data = path.read_bytes()
    require(sha256(data).hexdigest()==digest,"changed")
    return data


def local_pdf(queue,digest):
    if digest in queue.attachments:
        return verified_file(queue.attachments[digest],digest)
    session = queue.host.session
    if not queue.demo and session and session.owner==queue.firm["nip"] and session.year==str(queue.firm["year"]):
        for i,row in enumerate(session.rows):
            if row["digest"]==digest and row["output"]:
                return session.data(i)
    if not queue.demo and getattr(queue.host,"root",None):
        from .storage import lookup
        path = lookup(queue.host.root,queue.firm,digest)
        if path:
            return verified_file(path,digest)
    return None


class Preview(W.QWidget):
    def __init__(self,queue,row):
        super().__init__()
        self.queue = queue
        self.t = t = queue.t
        self.digest = row["digest"]
        self.page = 0
        self.zoom = 1
        self.doc = None
        box = W.QVBoxLayout(self)
        box.setContentsMargins(0,0,0,0)
        nav = W.QHBoxLayout()
        box.addLayout(nav)
        def control(text,fn):
            b = W.QPushButton(text)
            b.clicked.connect(lambda:fn())
            nav.addWidget(b)
            return b
        self.prev = control("‹",lambda:self.draw(-1))
        self.counter = W.QLabel("PDF")
        nav.addWidget(self.counter)
        self.next = control("›",lambda:self.draw(1))
        nav.addStretch()
        self.minus = control("−",lambda:self.draw(scale=0.8))
        self.fit = control(t("Dopasuj|Вписати"),lambda:self.draw(fit=True))
        self.plus = control("+",lambda:self.draw(scale=1.25))
        self.scroll = W.QScrollArea()
        self.scroll.setAlignment(Qt.AlignCenter)
        self.scroll.setStyleSheet("QScrollArea {border:1px solid #d5deeb;background:#e5eaf2;border-radius:6px}")
        self.image = W.QLabel()
        self.scroll.setWidget(self.image)
        box.addWidget(self.scroll,1)
        self.note = W.QLabel()
        self.note.setWordWrap(True)
        self.note.setAlignment(Qt.AlignCenter)
        box.addWidget(self.note,1)
        self.choose = W.QPushButton(t("Wybierz PDF z folderu roboczego|Вибрати PDF з робочої папки"))
        self.choose.clicked.connect(self.pick)
        box.addWidget(self.choose)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.draw)
        self.load()

    def pick(self):
        path,_ = W.QFileDialog.getOpenFileName(self,"PDF","","PDF (*.pdf)")
        if path:
            self.load(path)

    def load(self,path=None):
        t = self.t
        message = t("Oryginał jest przechowywany lokalnie. Wybierz wydzielony PDF tej faktury na tym komputerze.|Оригінал зберігається локально. Виберіть окремий PDF цієї фактури з робочої папки на цьому ПК.")
        if self.queue.demo:
            message = t("Brak PDF dla danych przykładowych.|Для прикладу немає вихідного PDF.")
        try:
            raw = verified_file(path,self.digest) if path else local_pdf(self.queue,self.digest)
            if raw:
                doc = pdf.open(stream=raw,filetype="pdf")
                require(not doc.needs_pass and len(doc),"no_pdf")
                self.doc = doc
                self.destroyed.connect(lambda:doc.close())
                if path:
                    self.queue.attachments[self.digest] = path
        except (OSError,ValueError,RuntimeError):
            message = t("Plik jest zmieniony, uszkodzony lub nie odpowiada tej fakturze.|Файл змінено, пошкоджено або він не відповідає цій фактурі.")
        self.note.setText(message)
        self.note.setVisible(self.doc is None)
        self.choose.setVisible(self.doc is None and not self.queue.demo)
        self.scroll.setVisible(self.doc is not None)
        for obj in (self.prev,self.next,self.minus,self.plus,self.fit):
            obj.setVisible(self.doc is not None)
        if self.doc is not None:
            self.timer.start(0)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self.doc is not None:
            self.timer.start(80)

    def draw(self,step=0,scale=1,fit=False):
        if self.doc is None:
            return
        self.page = max(0,min(self.page+step,len(self.doc)-1))
        self.zoom = 1 if fit else min(4,max(.5,self.zoom*scale))
        self.prev.setEnabled(self.page>0)
        self.next.setEnabled(self.page+1<len(self.doc))
        self.counter.setText(f"{self.page+1} / {len(self.doc)}")
        try:
            page = self.doc[self.page]
            factor = min(3200/max(page.rect.width,page.rect.height),
                         max(100,self.scroll.width()-24)*self.zoom/page.rect.width)
            image = QPixmap()
            require(image.loadFromData(page.get_pixmap(matrix=pdf.Matrix(factor,factor)).tobytes("png")),"no_pdf")
            self.image.setPixmap(image)
            self.image.resize(image.size())
            if step or fit:
                self.scroll.verticalScrollBar().setValue(0)
        except (ValueError,RuntimeError,ZeroDivisionError):
            self.image.setText(self.t("no_pdf"))
            self.image.adjustSize()


def open_pdf(queue,row):
    dialog = W.QDialog(queue)
    dialog.setWindowTitle("PDF   ·   "+row["fields"]["fields"]["number"])
    dialog.setWindowFlag(Qt.WindowMaximizeButtonHint)
    dialog.resize(780,870)
    W.QVBoxLayout(dialog).addWidget(Preview(queue,row))
    dialog.exec()
    dialog.deleteLater()
