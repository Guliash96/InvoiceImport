"""Two-language invoice review and approval dialogs."""
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from .pdf_ui import Preview
from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt

from . import gemini, shared, choices
from .domain import require
from .validate import amount
from .window import TABLES

CONTACT = ("Nazwa / imię i nazwisko|Назва / ПІБ","Ulica|Вулиця","Dom|Будинок","Lokal|Квартира",
           "Kod pocztowy|Індекс","Miasto|Місто")


def money(value,currency=""):
    try:
        n = Decimal(value)
        if not n.is_finite() or n.adjusted()>20:
            return "—"
        return (format(n,",.2f").replace(","," ").replace(".",",")+" "+currency).strip()
    except (InvalidOperation,TypeError):
        return "—"


def entries(t,postings,compact=False):
    lines = []
    for p in postings:
        side = t("Wn|Дебет" if p["side"]=="WN" else "Ma|Кредит")
        lines.append(f'{side}  {p["account"]}   {money(p["amount"],"PLN")}')
    return ("     ·     " if compact else "\n").join(lines)


def workspace(dialog,parent,row,width,height):
    dialog.setWindowFlag(Qt.WindowMaximizeButtonHint)
    if parent.demo:
        dialog.resize(width,height)
        return W.QVBoxLayout(dialog)
    bounds = dialog.screen().availableGeometry()
    dialog.resize(min(2048,bounds.width()-48),min(1200,bounds.height()-80))
    outer = W.QHBoxLayout(dialog)
    splitter = W.QSplitter(Qt.Horizontal)
    outer.addWidget(splitter)
    dialog.pdf = Preview(parent,row)
    splitter.addWidget(dialog.pdf)
    editor = W.QWidget()
    splitter.addWidget(editor)
    splitter.setSizes([570,910])
    return W.QVBoxLayout(editor)


def button(layout,text,fn,primary=False):
    b = W.QPushButton(text)
    b.setProperty("primary",primary)
    b.clicked.connect(lambda:fn())
    layout.addWidget(b)
    return b


def item(text):
    label = W.QLabel(text)
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    return label


def line(box):
    bar = W.QHBoxLayout()
    box.addLayout(bar)
    return bar


def grid_fields(layout,pairs,columns=2):
    grid = W.QGridLayout()
    layout.addLayout(grid)
    result = {}
    for i,(key,label,value) in enumerate(pairs):
        edit = W.QLineEdit(str(value or ""))
        grid.addWidget(item(label),2*(i//columns),i%columns)
        grid.addWidget(edit,2*(i//columns)+1,i%columns)
        result[key] = edit
    return result


def recalculate(table,columns):
    """Editing quantity, unit price or rate updates that line's net, VAT and gross."""
    from .validate import line_amounts
    def changed(item):
        if columns[item.column()] not in ("quantity","unitPrice","rate"):
            return
        row=item.row()
        def text(key):
            cell=table.item(row,columns.index(key))
            return cell.text().strip() if cell else ""
        values=line_amounts(text("quantity"),text("unitPrice"),text("rate"))
        if values:
            for key,value in zip(("net","vat","gross"),values):
                table.setItem(row,columns.index(key),W.QTableWidgetItem(value))
    table.itemChanged.connect(changed)


class Edit(W.QDialog):
    def __init__(self,parent,row):
        super().__init__(parent)
        self.t = t = parent.t
        self.row = row
        data = row["fields"]
        f = data["fields"]
        self.setWindowTitle(t("Edycja faktury|Редагування фактури")+"   ·   "+f["number"])
        box = workspace(self,parent,row,960,660)
        heading = item(t("Dane faktury|Дані фактури")+"     "+f["number"])
        heading.setObjectName("title")
        box.addWidget(heading)
        if row.get("approval"):
            box.addWidget(item(t("Po zapisaniu zmian zatwierdź fakturę ponownie.|Після збереження змін затвердьте фактуру повторно.")))
        self.kind = W.QComboBox()
        for key in ("invoice","advance","correction","proforma","other"):
            self.kind.addItem(t(key),key)
        kind = self.kind.findData(f.get("kind","other"))
        self.kind.setCurrentIndex(kind if kind>=0 else self.kind.findData("other"))
        box.addWidget(self.kind)
        self.fields = grid_fields(box,[(k,t(k),f.get(k)) for k in gemini.FIELDS],4)
        tabs = W.QTabWidget()
        box.addWidget(tabs,1)
        self.tables = {}
        for key,columns in TABLES.items():
            page = W.QWidget()
            tabs.addTab(page,t(key))
            layout = W.QVBoxLayout(page)
            rows = f.get(key,[])
            table = self.tables[key] = W.QTableWidget(len(rows),len(columns))
            choices.install(table,columns,t)
            table.setHorizontalHeaderLabels([t(k) for k in columns])
            table.horizontalHeader().setStretchLastSection(True)
            for i,r in enumerate(rows):
                for j,k in enumerate(columns):
                    table.setItem(i,j,W.QTableWidgetItem(r.get(k,"")))
            if key=="items":
                recalculate(table,columns)
            table.verticalHeader().setDefaultSectionSize(36)
            table.setHorizontalScrollMode(W.QAbstractItemView.ScrollPerPixel)
            if key=="items":
                table.setColumnWidth(0,170)
            if key=="split":
                table.setColumnWidth(0,190)
            layout.addWidget(table)
            bar = line(layout)
            button(bar,t("+ Dodaj wiersz|+ Додати рядок"),lambda a=table:a.insertRow(a.rowCount()))
            button(bar,t("Usuń wiersz|Видалити рядок"),lambda a=table:a.removeRow(a.currentRow()) if a.currentRow()>=0 else None)
            bar.addStretch()
        page = W.QWidget()
        tabs.addTab(page,t("Kraje i VAT|Країни й ПДВ"))
        self.trade = grid_fields(W.QVBoxLayout(page),[(k,t(k),f.get(k)) for k in gemini.TRADE],3)
        page = W.QWidget()
        scroll = W.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        tabs.addTab(scroll,t("Strony i płatność|Сторони й оплата"))
        self.fields.update(grid_fields(W.QVBoxLayout(page),[(k,t(k),f.get(k,"")) for k in gemini.EXTRA],3))
        for fields in (self.fields,self.trade):
            for key in fields.keys() & choices.CHOICES.keys():
                old=fields[key]
                select=choices.Select(key,t)
                select.setText(old.text())
                old.parentWidget().layout().replaceWidget(old,select)
                old.hide()
                fields[key]=select
        for key in f.get("ocrReview",[]):
            if key in self.fields:
                self.fields[key].setStyleSheet("background:#ffedc4;color:#754200")
        self.reason = W.QLineEdit(data["reason"])
        self.reason.setPlaceholderText(t("Powód / komentarz|Причина / коментар"))
        box.addWidget(self.reason)
        self.check = W.QCheckBox(t("Sprawdzono fakturę i wszystkie strony|Фактуру й усі сторінки перевірено"))
        self.check.setChecked(data["checked"])
        box.addWidget(self.check)
        bar = line(box)
        self.decision = W.QComboBox()
        for k in ("","defer","duplicate","exclude"):
            self.decision.addItem(t(k or "W kolejce|У черзі"),k)
        self.decision.setCurrentIndex(self.decision.findData(data["decision"]))
        bar.addWidget(self.decision)
        bar.addStretch()
        button(bar,t("Anuluj|Скасувати"),self.reject)
        button(bar,t("Zapisz|Зберегти"),self.save,True)

    def save(self):
        from .cloud import Client
        f = deepcopy(self.row["fields"]["fields"])
        f.update({k:v.text().strip() for k,v in self.fields.items()})
        f["kind"] = self.kind.currentData()
        if any(v.text().strip() or k in f for k,v in self.trade.items()):
            f.update({k:v.text().strip() for k,v in self.trade.items()})
        for key,a in self.tables.items():
            f[key] = [{k:(a.item(i,j).text().strip() if a.item(i,j) else "")
                       for j,k in enumerate(TABLES[key])} for i in range(a.rowCount())]
        for r in [f,*f["items"],*f["vatGroups"],*f["split"]]:
            for key in ("net","gross","vat","amount","quantity","unitPrice"):
                if key in r:
                    r[key] = gemini.normalize_number(r[key], f.get("currency") if key != "quantity" else None)
        self.result_row = dict(fields=f,digest=self.row["digest"],checked=self.check.isChecked(),
                               reason=self.reason.text().strip(),decision=self.decision.currentData())
        try:
            require(self.result_row["reason"] or self.result_row["decision"] not in ("duplicate","exclude"))
            Client.payload(self.parent().firm,self.result_row)
        except ValueError:
            return W.QMessageBox.warning(self,"InvoiceImport",self.t("Sprawdź NIP, numer, rok i powód|Звірте NIP, номер, рік і причину"))
        self.accept()


class Booking(W.QDialog):
    def __init__(self,parent,row):
        super().__init__(parent)
        self.t = t = parent.t
        self.row,self.firm,self.data = row,parent.firm,parent.data
        f = row["fields"]["fields"]
        route,tax = shared.direction(self.firm,f)
        self.sale = route=="sale"
        self.tax = tax
        role = "buyer" if self.sale else "seller"
        self.detected = {k:f.get(role+k[0].upper()+k[1:],"") for k in shared.ADDRESS}
        a = row["approval"] or {}
        self.setWindowTitle(t("Kontrahent i konta księgowe|Контрагент і рахунки обліку")+"   /   "+f["number"])
        root = workspace(self,parent,row,1040,672)
        header = item(f'{t(route)}    ·    {f["number"]}    ·    {f["issue"]}    ·    {money(f["gross"],f["currency"])}')
        header.setObjectName("headline")
        root.addWidget(header)
        content = line(root)
        left,right = W.QVBoxLayout(),W.QVBoxLayout()
        content.addLayout(left,4)
        content.addSpacing(15)
        content.addLayout(right,6)
        for layout,title in ((left,"Kontrahent|Контрагент"),(right,"Konta księgowe|Рахунки бухгалтерського обліку")):
            section = item(t(title))
            section.setObjectName("section")
            layout.addWidget(section)
        left.addWidget(item(("NIP   "+tax) if tax else t("Osoba fizyczna · bez NIP|Фізособа · без NIP")))
        self.cards = [c for c in self.data["cards"] if shared.tax_of(c)==tax]
        self.cards.sort(key=lambda c:c["name"].casefold())
        self.party = W.QComboBox()
        self.party.setEditable(True)
        self.party.setInsertPolicy(W.QComboBox.NoInsert)
        self.party.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.party.addItem(t("+ Nowy kontrahent|+ Новий контрагент"),None)
        for c in self.cards:
            suffix = t("Nowy|Новий") if not c["fk_position"] else (t("Nr w Symfonii |№ у Symfonia ")+str(c["fk_position"]))
            self.party.addItem(c["name"]+"   ·   "+suffix,c["id"])
        self.party.setToolTip(t("Numer w kartotece kontrahentów Symfonii|Номер у довіднику контрагентів Symfonia"))
        self.party.completer().setFilterMode(Qt.MatchContains)
        left.addWidget(self.party)
        self.edits = grid_fields(left,[(k,t(label),"") for k,label in zip(shared.ADDRESS,CONTACT)])
        self.saved = a
        self.party.currentIndexChanged.connect(self.fill)
        self.party.setCurrentIndex(self.party.findData(a["party"]) if a else int(bool(tax) and len(self.cards)==1))
        if not tax and not a:
            matches=[i for i,c in enumerate(self.cards,1) if c["name"].casefold()==self.detected["name"].casefold()]
            if len(matches)==1:
                self.party.setCurrentIndex(matches[0])
        self.fill()
        if not tax and not a and getattr(parent,"demo",False):
            for edit,value in zip(self.edits.values(),("Anna Testowa","Letnia","3","","00-001","Testowo")):
                edit.setText(value)
        left.addWidget(item(t("Daty dokumentu|Дати документа")))
        keys = ["operation","due"]+([] if self.sale else ["received"])
        default = f["issue"] if parent.demo else ""
        self.dates = grid_fields(left,[(k,t("due_optional" if k=="due" else "missing_"+k),a.get(k,f.get(k,default))) for k in keys])
        if not self.sale and not self.dates["received"].text():
            try:
                self.dates["received"].setText(shared.received_on(f["issue"]))
            except (ValueError,TypeError):
                pass
        for key, edit in self.dates.items():
            edit.setPlaceholderText("YYYY-MM-DD" if key!="due" else t("YYYY-MM-DD (jak data operacji)|YYYY-MM-DD (як дата операції)"))
        left.addStretch()
        self.confirm = W.QCheckBox(t("Potwierdzam dane, daty i płatność przelewem|Дані, дати й оплату переказом перевірено"))
        left.addWidget(self.confirm)
        self.accounts = shared.usable(self.data["accounts"])
        details = W.QListWidget()
        for r in f.get("items",[]):
            rate = r.get("rate","")
            details.addItem(f'{r.get("description","")}   ·   {money(r.get("net"),"PLN")}   ·   VAT {rate}'+("%" if rate.isdigit() else ""))
        details.setMaximumHeight(95)
        right.addWidget(details)
        bar = line(right)
        bar.addWidget(item(t("Podział netto|Сума без ПДВ")))
        bar.addStretch()
        button(bar,t("+ Dodaj konto|+ Додати рахунок"),self.add)
        button(bar,t("Usuń|Видалити"),self.remove)
        self.split = W.QTableWidget(0,2)
        self.split.verticalHeader().setDefaultSectionSize(42)
        self.split.setColumnWidth(1,124)
        self.split.setHorizontalHeaderLabels([t("account"),t("net")])
        self.split.horizontalHeader().setSectionResizeMode(0,W.QHeaderView.Stretch)
        right.addWidget(self.split)
        hint = ""
        try:
            learned = {r["approval"]["split"][0]["account"] for r in self.data["rows"]
                       if r.get("approval") and r["contractor_id"]==self.party.currentData()
                       and len(r["approval"]["split"])==1 and r["fields"]["fields"].get("kind")==f.get("kind")
                       and r["fields"]["fields"].get("seller")==f.get("seller")
                       and {x.get("category") for x in r["fields"]["fields"]["items"]}=={x.get("category") for x in f["items"]}}
            if len(learned)==1 and not (a or f.get("split")):
                proposed=[dict(account=learned.pop(),amount=f["net"])]
                hint=t("Konto z poprzednich zatwierdzeń|Рахунок з попередніх затверджень")
            else:
                proposed = a.get("split") or shared.suggest(self.data["accounts"],route,f)
        except (ValueError,KeyError) as exc:
            proposed = [dict(account="",amount=f.get("net",""))]
            hint = t(str(exc) or "amounts")+"   ·   "+t("Wybierz ręcznie|Виберіть вручну")
        for p in proposed:
            self.add(p["account"],p["amount"])
        self.vat = self.account(("22",),a.get("vatAccount","221-1" if self.sale else "221-2"))
        bar = line(right)
        bar.addWidget(item(t("Konto VAT|Рахунок ПДВ")))
        bar.addWidget(self.vat,1)
        self.vat.setEnabled(bool(amount(f["vat"])))
        if f.get("payment") not in ("","transfer",None):
            hint=t("Ten format obsługuje tylko przelew. Sprawdź sposób płatności.|Цей формат підтримує лише переказ. Звірте спосіб оплати.")
            self.confirm.setEnabled(False)
        self.preview = item(hint or t("Sprawdź, czy sumy po stronie Wn i Ma są równe.|Перевірте, чи збігаються суми за дебетом і кредитом."))
        self.preview.setObjectName("preview")
        self.preview.setMinimumHeight(98)
        right.addWidget(self.preview)
        bar = line(root)
        bar.addWidget(item(t("Sprawdź dane przed zatwierdzeniem|Звірте дані перед затвердженням")),1)
        button(bar,t("Anuluj|Скасувати"),self.reject)
        button(bar,t("Sprawdź bilans|Перевірити баланс"),self.validate)
        button(bar,t("Zatwierdź fakturę|Затвердити фактуру"),lambda:self.validate(True),True)

    def fill(self):
        i = self.party.currentIndex()
        values = shared.address(self.cards[i-1]) if i>0 else self.detected
        if i>0 and self.saved.get("party")==self.party.currentData():
            values = self.saved["card"]
        for k,edit in self.edits.items():
            edit.setText(values.get(k,""))
            edit.setReadOnly(i>0 and k=="name")
        if hasattr(self,"confirm"):
            self.confirm.setChecked(False)

    def account(self,prefix,code):
        combo = W.QComboBox()
        combo.setEditable(True)
        combo.setInsertPolicy(W.QComboBox.NoInsert)
        combo.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        for key,a in self.accounts.items():
            if key.startswith(prefix) and not a.get("directory"):
                combo.addItem(key+"   "+a["name"],key)
        combo.completer().setFilterMode(Qt.MatchContains)
        combo.setCurrentIndex(combo.findData(code))
        return combo

    def add(self,code="",value=""):
        i = self.split.rowCount()
        self.split.insertRow(i)
        self.split.setCellWidget(i,0,self.account(("7","8") if self.sale else ("3","4","5"),code))
        self.split.setItem(i,1,W.QTableWidgetItem(value))

    def remove(self):
        if self.split.rowCount():
            self.split.removeRow(self.split.currentRow() if self.split.currentRow()>=0 else self.split.rowCount()-1)

    def validate(self,finish=False):
        t = self.t
        try:
            require(self.party.currentIndex()>=0 and self.party.currentText()==self.party.itemText(self.party.currentIndex()),"card_conflict")
            split = [dict(account=self.split.cellWidget(i,0).currentText().split(" ")[0],
                          amount=gemini.normalize_number(self.split.item(i,1).text().strip(), "PLN"))
                     for i in range(self.split.rowCount())]
            choice = dict(party=self.party.currentData(),card={k:e.text().strip() for k,e in self.edits.items()},
                          payment="transfer",confirmed=self.confirm.isChecked(),split=split,
                          vatAccount=self.vat.currentText().split(" ")[0],
                          **{k:e.text().strip() for k,e in self.dates.items()})
            require(choice["confirmed"],"Potwierdź dane kontrahenta, daty i przelew|Підтвердьте дані контрагента, дати й оплату переказом")
            if not self.parent().demo and self.party.currentData():
                assigned=next((r["txt_id"] for r in self.data["ids"] if r["contractor_id"]==self.party.currentData()),None)
                require(assigned,"ambiguous_id")
                choice["txtId"]=str(assigned)
            self.choice = shared.approval(self.firm,self.data["accounts"],self.data["cards"],self.row,choice)
            text = entries(t,self.choice["postings"])
            self.preview.setText(text)
            if finish and W.QMessageBox.question(self,"InvoiceImport",text+"\n\n"+t("Zatwierdzić fakturę do eksportu?|Затвердити фактуру для експорту?"),
                    W.QMessageBox.Yes|W.QMessageBox.No,W.QMessageBox.No)==W.QMessageBox.Yes:
                self.accept()
        except (ValueError,KeyError,TypeError) as exc:
            self.preview.setText(t("blocked")+"   ·   "+t(str(exc) or "amounts"))