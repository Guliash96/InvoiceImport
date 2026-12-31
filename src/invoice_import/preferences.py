"""Per-user Windows settings and opt-in DPAPI login."""
import ctypes as ct
import json
import os
from pathlib import Path


from PySide6 import QtWidgets as W
from PySide6.QtCore import QSettings
from . import storage
from .domain import require

HOME = Path(os.environ.get("LOCALAPPDATA",Path.home()))/"InvoiceImport"



def config():
    return QSettings(str(HOME/"settings.ini"),QSettings.IniFormat)


def protect(data,decode=False):
    class Blob(ct.Structure):
        _fields_ = [("size",ct.c_uint32),("buffer",ct.c_void_p)]
    buf = ct.create_string_buffer(data)
    original, result = Blob(len(data),ct.addressof(buf)),Blob()
    crypt = ct.windll.crypt32
    fn = crypt.CryptUnprotectData if decode else crypt.CryptProtectData
    if not fn(ct.byref(original),None,None,None,None,1,ct.byref(result)):
        raise ct.WinError()
    try:
        return ct.string_at(result.buffer,result.size)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(result.buffer))


def credentials():
    try:
        data=json.loads(protect((HOME/"login.dpapi").read_bytes(),True))
        if isinstance(data,list) and len(data)==2 and all(isinstance(s,str) for s in data):
            return tuple(data)
    except (OSError,ValueError):
        pass
    return "", ""


def save_login(email="",password=""):
    path=HOME/"login.dpapi"
    if not password:
        path.unlink(missing_ok=True)
        return
    storage.directory(HOME)
    storage.intake._write(path,protect(json.dumps([email,password]).encode()))


def setup(host):
    t = host.t
    cfg = config()
    dlg = W.QDialog(host)
    dlg.setWindowTitle(t("Ustawienia|Налаштування")+"  ·  InvoiceImport")
    dlg.setMinimumWidth(580)
    layout = W.QFormLayout(dlg)
    language = W.QComboBox()
    language.addItems(["PL","UA"])
    language.setCurrentText(host.language)
    layout.addRow("Język / Мова",language)
    row = W.QHBoxLayout()
    root = W.QLineEdit(str(cfg.value("root","")))
    row.addWidget(root,1)
    pick = W.QPushButton(t("Wybierz…|Вибрати…"))
    def browse():
        path = W.QFileDialog.getExistingDirectory(dlg,t("Folder roboczy|Робоча папка"),root.text())
        if path:
            root.setText(path)
    pick.clicked.connect(browse)
    row.addWidget(pick)
    layout.addRow(t("Folder roboczy|Робоча папка"),row)
    def hint(msg):
        label = W.QLabel(t(msg))
        label.setWordWrap(True)
        layout.addRow(label)
    hint("Wybierz osobny, pusty lub wspólny folder. Wczytuj PDF spoza niego.|Виберіть окрему порожню або спільну папку. Вхідні PDF зберігайте за її межами.")
    hint("Gemini · ustawienia wspólne w Administracji|Gemini · спільні налаштування в Адмініструванні")
    bar = W.QHBoxLayout()
    layout.addRow(bar)
    def save():
        try:
            path = storage.initialize(root.text())
            storage.directory(HOME)
            cfg.setValue("root",str(path))
            cfg.setValue("language",language.currentText())

            cfg.sync()
            require(cfg.status()==QSettings.NoError,"folder")
            host.root,host.language = path,language.currentText()
            host.translate()
            dlg.accept()
        except (ValueError,OSError):
            W.QMessageBox.warning(dlg,"InvoiceImport",t("Sprawdź folder, prawo zapisu.|Перевірте папку, право запису."))
    for label,callback in (("Anuluj|Скасувати",dlg.reject),("Zapisz|Зберегти",save)):
        button = W.QPushButton(t(label))
        button.clicked.connect(callback)
        bar.addWidget(button)
    return dlg.exec()
