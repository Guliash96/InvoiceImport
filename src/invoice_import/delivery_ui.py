"""P7 operator actions. No import is performed by this dialog."""
from pathlib import Path
from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt
from . import delivery


class DeliveryDialog(W.QDialog):
    def __init__(self,window):
        super().__init__(window)
        self.session=window.session
        self.t=window.t
        self.resize(820,520)
        self.setWindowTitle(self.t("Pliki do importu · TEST|Файли для імпорту · TEST"))
        layout=W.QVBoxLayout(self)
        self.owner=W.QLabel()
        self.owner.setTextFormat(Qt.PlainText)
        layout.addWidget(self.owner)
        layout.addWidget(W.QLabel(self.t("Tryb testowy · bez połączenia z Symfonią|Тестовий режим · без підключення до Symfonia")))
        sources=W.QHBoxLayout()
        layout.addLayout(sources)
        self.button(sources,"Kontrahenci z Symfonii · TXT|Контрагенти з Symfonia · TXT",lambda:self.choose(False))
        self.button(sources,"Mapa ID · JSON|Карта ID · JSON",lambda:self.choose(True))
        self.source_label=W.QLabel()
        self.source_label.setTextFormat(Qt.PlainText)
        layout.addWidget(self.source_label)
        self.tabs=W.QTabWidget()
        layout.addWidget(self.tabs)
        create=W.QWidget()
        self.tabs.addTab(create,self.t("Wybór dokumentów|Вибір документів"))
        box=W.QVBoxLayout(create)
        self.list=W.QListWidget()
        box.addWidget(self.list)
        self.button(box,"Utwórz i sprawdź TXT|Створити й звірити TXT",self.create)
        close=W.QWidget()
        self.tabs.addTab(close,self.t("Wynik importu|Результат імпорту"))
        box=W.QVBoxLayout(close)
        self.batches=W.QComboBox()
        self.batches.currentIndexChanged.connect(self.show_batch)
        box.addWidget(self.batches)
        self.table=W.QTableWidget(0,3)
        self.table.setHorizontalHeaderLabels([self.t(k) for k in ("number","Wynik|Результат","Powód|Причина")])
        self.table.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
        box.addWidget(self.table)
        self.commit=self.button(box,"Potwierdź wynik|Підтвердити результат",self.confirm)
        self.commit.setEnabled(False)
        try:
            self.reload()
        except ValueError as exc:
            if str(exc) not in ("directory_owner","directory_format","directory_position",
                                "stale_directory","txt_id","id_owner"):
                raise
            self.source_label.setText(self.t(str(exc)))

    def button(self,layout,key,fn):
        button=W.QPushButton(self.t(key))
        button.clicked.connect(fn)
        layout.addWidget(button)
        return button

    def choose(self,book):
        path,_=W.QFileDialog.getOpenFileName(self,"FK",filter="JSON (*.json)" if book else "TXT (*.txt *.TXT)")
        if not path:
            return
        s=self.session
        previous=s.directory_path,s.book_path,s.directory_token
        if book:
            s.book_path=Path(path)
        else:
            s.directory_path=Path(path)
        s.directory_token=None
        try:
            self.reload()
        except (ValueError,OSError,KeyError,TypeError) as exc:
            s.directory_path,s.book_path,s.directory_token=previous
            W.QMessageBox.warning(self,"FK",self.t(str(exc)) if str(exc) in (
                "directory_owner","id_owner","txt_id","directory_position") else self.t("directory_format"))

    def reload(self):
        s=self.session
        available,report=delivery.candidates(s)
        directory=s.directory_path.name if s.directory_path.is_file() else self.t("directory_missing")
        self.source_label.setText(directory+"   ·   "+(s.book_path.name if s.book_path else "accounting.json"))
        company=s.context.get("plan",{}).get("company") or s.context.get("name","")
        self.owner.setText(f"{company}   ·   NIP {s.owner}   ·   {s.year}")
        self.list.clear()
        for i,line in enumerate(report):
            state=line["status"]
            reasons=" · ".join(self.t(k) for k in line["issues"])
            label=line["number"] or line["name"]
            item=W.QListWidgetItem(f"{i+1}     {label}    ·    {self.t(state)}    {reasons}")
            if i in available:
                item.setCheckState(Qt.Unchecked)
            else:
                item.setFlags(Qt.NoItemFlags)
            self.list.addItem(item)
        self.batches.clear()
        for meta in reversed(delivery.history(s)):
            if meta["year"]==s.year:
                status=meta.get("result",{}).get("status","unknown")
                self.batches.addItem(f"{meta['created'][:19]} UTC   ·   {meta['id'][:16]}   ·   {self.t(status)}",meta)
        self.show_batch()

    def error(self):
        W.QMessageBox.warning(self,"TEST-P8.1",self.t(
            "Sprawdź wybór, pliki, pola i wynik każdego dokumentu. Ponownie otwórz pliki do importu.|"
            "Перевірте вибір, файли, поля й результат кожного документа. Повторно відкрийте файли для імпорту."))

    def create(self):
        selected=[i for i in range(self.list.count()) if self.list.item(i).checkState()==Qt.Checked]
        try:
            path=delivery.create(self.session,selected)
            self.reload()
            W.QMessageBox.information(self,"TEST-P8.1",str(path))
        except (ValueError,OSError,KeyError,TypeError) as exc:
            if str(exc) in ("stale_directory","directory_owner","id_owner"):
                self.list.clear()
                W.QMessageBox.warning(self,"FK",self.t(str(exc)))
            else:
                self.error()

    def show_batch(self):
        meta=self.batches.currentData()
        self.table.setRowCount(0)
        self.commit.setEnabled(bool(meta and "result" not in meta))
        if not meta:
            return
        for key,doc in meta["documents"].items():
            i=self.table.rowCount()
            self.table.insertRow(i)
            name=W.QTableWidgetItem(f"{doc['index']} · {doc['number']}")
            name.setData(Qt.UserRole,key)
            name.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(i,0,name)
            choice=W.QComboBox()
            for state in ("unknown","accepted","rejected"):
                choice.addItem(self.t(state),state)
            reason=W.QLineEdit()
            if "result" in meta:
                result=meta["result"]["documents"][key]
                choice.setCurrentIndex(choice.findData(result["state"]))
                choice.setEnabled(False)
                reason.setText(result["reason"])
                reason.setReadOnly(True)
            self.table.setCellWidget(i,1,choice)
            self.table.setCellWidget(i,2,reason)

    def confirm(self):
        meta=self.batches.currentData()
        decisions={self.table.item(i,0).data(Qt.UserRole):
                   (self.table.cellWidget(i,1).currentData(),self.table.cellWidget(i,2).text())
                   for i in range(self.table.rowCount())}
        if any(state=="unknown" or (state=="rejected" and not reason.strip())
               for state,reason in decisions.values()):
            return self.error()
        if W.QMessageBox.question(self,"TEST-P8.1",self.t(
                "Zapisać ostateczny wynik dla wszystkich pozycji?|Зберегти остаточний результат для всіх документів?"),
                W.QMessageBox.Yes|W.QMessageBox.No,W.QMessageBox.No)!=W.QMessageBox.Yes:
            return
        try:
            status=delivery.confirm(self.session,meta["id"],decisions)
            self.reload()
            W.QMessageBox.information(self,"TEST-P8.1",self.t(status))
        except (ValueError,OSError,KeyError,TypeError):
            self.error()
