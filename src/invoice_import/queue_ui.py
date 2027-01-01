"""Shared queue, directory, event timeline and recoverable batches."""
import csv
from datetime import datetime
from . import quick,storage
from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap

from .delivery import FILES
from .pdf_ui import open_pdf

from . import shared
from .booking_ui import Booking, Edit, button, item, line, money, entries
from .window import Task

from .theme import STYLE

ISSUED = "Plik utworzony|Файл створено"
STATES = {"accepted":"accepted","rejected":"rejected","issued":ISSUED,"ready":"Do eksportu|До експорту","draft":"Do zatwierdzenia|До затвердження",
          "review":"Do sprawdzenia|До перевірки","defer":"Odłożona|Відкладено","exclude":"Wykluczona|Виключено",
          "duplicate":"Duplikat|Дублікат"}
KINDS = {"invoice":"Zwykła|Звичайна","advance":"Zaliczkowa|Авансова","correction":"Korygująca|Коригувальна",
         "proforma":"Pro forma|Проформа","other":"Inna|Інша"}
COLORS = {"ready":("#d9f4e6","#146340"),"issued":("#e8e5fb","#514790"),"draft":("#d9eaff","#154c94"),
          "review":("#fff0cc","#89510a")}


def named(text,name):
    label = item(text)
    label.setObjectName(name)
    return label


def panel(layout):
    frame = W.QFrame()
    frame.setObjectName("panel")
    layout.addWidget(frame)
    box = W.QVBoxLayout(frame)
    box.setContentsMargins(16,12,16,12)
    return box


def status_badge(text,state):
    label = named(text,"status")
    label.setWordWrap(False)
    bg,fg = COLORS.get(state,("#eef1f5","#4f6176"))
    label.setStyleSheet(f"background:{bg};color:{fg}")
    label.setAlignment(Qt.AlignCenter)
    return label


def icon(key,color="#154c88"):
    paths = {
        "invoice":"M5 3h10l4 4v14H5z M14 3v5h5 M9 12h6 M9 16h5",
        "people":"M10 12a4 4 0 1 0 0-8 4 4 0 1 0 0 8 M3 20v-1a7 5 0 0 1 14 0v1 M17 5a4 4 0 0 1 0 7 M19 15q3 1 3 5",
        "folder":"M2 6q0-2 2-2h6l3 3h7q2 0 2 2v9q0 2-2 2H4q-2 0-2-2z M2 10h20",
        "clock":"M3 12a9 9 0 1 0 9-9q-5 0-9 5 M3 3v5h5 M12 7v5l4 2",
        "search":"M10 17a7 7 0 1 0 0-14 7 7 0 1 0 0 14 M15 15l6 6",
        "edit":"M4 16L16 4q2-2 4 0t0 4L8 20l-5 1z M14 6l4 4",
        "save":"M12 3v12 M7 10l5 5 5-5 M4 15v5h16v-5",
        "check":"M3 12l6 6L21 6",
    }
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 24 24"><path d="{paths[key]}" fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"/></svg>'
    pix = QPixmap()
    pix.loadFromData(svg.encode(),"SVG")
    return QIcon(pix)


def table(headers):
    obj = W.QTableWidget(0,len(headers))
    obj.setHorizontalHeaderLabels(headers)
    obj.setSelectionBehavior(W.QAbstractItemView.SelectRows)
    obj.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
    obj.verticalHeader().hide()
    obj.setShowGrid(False)
    obj.setAlternatingRowColors(False)
    obj.horizontalHeader().setDefaultAlignment(Qt.AlignLeft|Qt.AlignVCenter)
    obj.verticalHeader().setDefaultSectionSize(49)
    obj.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
    obj.setHorizontalScrollMode(W.QAbstractItemView.ScrollPerPixel)
    return obj


def populate(view,rows):
    view.setRowCount(0)
    view.setRowCount(len(rows))
    for i,values in enumerate(rows):
        for j,value in enumerate(values):
            obj = W.QTableWidgetItem(str(value))
            obj.setToolTip(str(value))
            view.setItem(i,j,obj)


def stamp(iso):
    return datetime.fromisoformat(iso).astimezone().strftime("%d.%m.%Y   %H:%M")


class Queue(W.QDialog):
    def __init__(self,parent,client,firm,demo=False):
        super().__init__(parent)
        self.host = parent
        self.t = t = parent.t
        self.client,self.firm,self.demo = client,firm,demo
        self.worker = self.data = None
        self.drafts = {}
        self.attachments = {}
        self.visible = []
        self.modal = False
        self.setWindowTitle("InvoiceImport   /   "+firm["name"])
        self.setStyleSheet(STYLE)
        self.resize(1190,692 if demo else 760)
        self.setMinimumSize(980,600)
        self.setWindowFlags(self.windowFlags()|Qt.WindowMaximizeButtonHint)
        box = W.QVBoxLayout(self)
        box.setContentsMargins(0,0,0,0)
        box.setSpacing(0)
        mast = W.QFrame()
        mast.setObjectName("mast")
        box.addWidget(mast)
        bar = W.QHBoxLayout(mast)
        bar.setContentsMargins(22,12,22,12)
        logo = item("")
        logo.setPixmap(icon("invoice","#ffffff").pixmap(28,28))
        bar.addWidget(logo)
        bar.addWidget(named("InvoiceImport","brand"))
        bar.addSpacing(14)
        bar.addWidget(named("DEMO" if demo else "1.1.5","badge"))
        bar.addStretch()
        bar.addWidget(named(firm["name"].removesuffix("  /  DEMO"),"firm"))
        bar.addSpacing(12)
        identity = item(f'NIP {firm["nip"]}     ·     {firm["year"]}')
        identity.setWordWrap(False)
        bar.addWidget(identity)
        if not demo:
            bar.addSpacing(15)
            bar.addWidget(item(client.email))
            if client.profile["budget"]["percent"]>=80:
                warning=item(t("Budżet|Бюджет")+f" {client.profile['budget']['percent']}%")
                warning.setStyleSheet("color:#fff2b0;font-weight:bold")
                bar.addWidget(warning)
            button(bar,t("Wyloguj|Вийти"),self.sign_out)
        self.tabs = W.QTabWidget()
        self.tabs.setDocumentMode(True)
        box.addWidget(self.tabs,1)
        def page(title,key):
            widget = W.QWidget()
            widget.setObjectName("page")
            self.tabs.addTab(widget,icon(key),t(title))
            layout = W.QVBoxLayout(widget)
            layout.setContentsMargins(24,16,24,4)
            layout.setSpacing(12)
            return layout
        queue = page("Faktury|Фактури","invoice")
        actions = line(queue)
        self.title = named(t("Faktury|Фактури"),"title")
        actions.addWidget(self.title)
        self.count = named("","muted")
        actions.addWidget(self.count)
        actions.addStretch()
        self.selected_pdfs = []
        if not demo and client.role in ("admin","manager","accountant"):
            self.import_pdf = button(actions,t("Sprawdź PDF|Перевірити PDF"),self.pick_pdf,True)
            self.import_pdf.setIcon(icon("invoice","white"))
            button(actions,t("Folder PDF|Папка PDF"),self.pick_folder)
            button(actions,t("Wznów|Відновити"),self.resume_session)
            self.setAcceptDrops(True)
        self.all_ready = button(actions,t("Zaznacz gotowe|Вибрати готові"),self.select_ready)
        self.all_ready.setIcon(icon("check"))
        self.issue = button(actions,t("Utwórz pliki do importu|Створити файли для імпорту"),self.export,True)
        self.issue.setIcon(icon("save","white"))
        self.issue.setToolTip(t("Eksport zaznaczonych faktur do plików TXT dla Symfonii|Створити TXT для імпорту вибраних фактур у Symfonia"))
        search = line(queue)
        self.search = W.QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search","#58708c"),W.QLineEdit.LeadingPosition)
        self.search.setPlaceholderText(t("Numer, NIP lub kontrahent|Номер, NIP або контрагент"))
        search.addWidget(self.search,2)

        def selector(title,values):
            combo = W.QComboBox()
            combo.setAccessibleName(t(title))
            combo.setToolTip(t(title))
            combo.addItem(t(title),"")
            for key,caption in values.items():
                combo.addItem(t(caption),key)
            search.addWidget(combo)
            combo.currentIndexChanged.connect(self.render)
            return combo
        self.direction = selector("Zakup i sprzedaż|Закупівлі й продажі",{"purchase":"Zakup|Закупівлі","sale":"Sprzedaż|Продажі"})
        self.kind = selector("Wszystkie typy|Усі типи фактур",KINDS)
        self.filter = selector("Wszystkie statusy|Усі статуси",STATES)
        self.period = selector("Cały rok|Увесь рік",{i:f'{firm["year"]}-{i:02}' for i in range(1,13)})
        self.reset = button(search,t("Wyczyść|Скинути"),self.clear_filters)
        self.reset.setObjectName("link")
        self.invoices = table([t(k) for k in ("number","Data|Дата","Zakup / sprzedaż|Напрям","Typ faktury|Тип фактури",
                                              "Kontrahent|Контрагент","Brutto|З ПДВ","Status|Статус")])
        head = self.invoices.horizontalHeader()
        for col,width in ((1,113),(2,145),(3,135),(5,151),(6,172)):
            head.setSectionResizeMode(col,W.QHeaderView.Fixed)
            self.invoices.setColumnWidth(col,width)
        head.setMinimumSectionSize(106)
        self.invoices.horizontalHeaderItem(5).setTextAlignment(Qt.AlignRight|Qt.AlignVCenter)
        self.invoices.horizontalHeaderItem(6).setTextAlignment(Qt.AlignCenter)
        queue.addWidget(self.invoices,1)
        summary = line(queue)
        self.metrics = []
        for state in ("review","draft","ready","issued"):
            metric = named("","muted")
            summary.addWidget(metric)
            self.metrics.append(metric)
            summary.addSpacing(12)
        summary.addStretch()
        self.selected_count = named("","muted")
        summary.addWidget(self.selected_count)
        info = panel(queue)
        bar = line(info)
        self.subject = named("","section")
        bar.addWidget(self.subject,1)
        self.amounts = named("","muted")
        self.amounts.setWordWrap(False)
        bar.addWidget(self.amounts)
        bar = line(info)
        self.detail = named("","muted")
        bar.addWidget(self.detail,1)
        self.pdf_button = button(bar,t("Otwórz PDF|Відкрити PDF"),self.show_pdf)
        self.pdf_button.setIcon(icon("invoice"))
        self.pdf_button.setVisible(not demo)
        self.edit = button(bar,t("Edytuj fakturę|Редагувати фактуру"),lambda:self.open(False))
        self.edit.setIcon(icon("edit"))
        self.book = button(bar,t("Kontrahent i konta księgowe|Контрагент і рахунки обліку"),lambda:self.open(True),True)
        directory = page("Kontrahenci|Контрагенти","people")
        directory.addWidget(named(t("Kontrahenci|Контрагенти"),"title"))
        self.find = W.QLineEdit()
        self.find.setClearButtonEnabled(True)
        self.find.addAction(icon("search"),W.QLineEdit.LeadingPosition)
        self.find.setPlaceholderText(t("Nazwa, NIP, adres lub numer kontrahenta|Назва, NIP, адреса або номер контрагента"))
        directory.addWidget(self.find)
        self.directory = table([t(k) for k in ("Nazwa|Назва","NIP","Adres|Адреса","Nr w Symfonii|№ у Symfonia","ID w pliku|ID у файлі","Status|Статус")])
        self.directory.horizontalHeaderItem(3).setToolTip(t("Numer pozycji w kartotece kontrahentów Symfonii|Номер контрагента в довіднику Symfonia"))
        directory.addWidget(self.directory)
        if not demo:
            button(line(directory),t("Edytuj adres|Редагувати адресу"),self.edit_card)
        history = page("Pliki do importu|Файли для імпорту","folder")
        history.addWidget(named(t("Pliki do importu w Symfonii|Файли для імпорту в Symfonia"),"title"))
        history.addWidget(named(t("Utworzenie pliku nie potwierdza importu. Kopię zapisz w innym folderze.|Створення файлу не підтверджує імпорт. Зберігайте копію в іншій папці."),"muted"))
        self.batches = table([t(k) for k in ("Utworzono|Створено","Pliki|Файли","Numery faktur|Номери фактур","Folder|Папка")])
        self.batches.setSelectionMode(W.QAbstractItemView.SingleSelection)
        self.batches.setWordWrap(False)
        history.addWidget(self.batches)
        self.file_list = named("","preview")
        history.addWidget(self.file_list)
        self.batches.itemSelectionChanged.connect(self.describe_files)
        copy_bar = line(history)
        if not demo:
            button(copy_bar,t("Wynik importu|Результат імпорту"),self.record_result)
        copy_bar.addStretch()
        self.recover = button(copy_bar,t("Zapisz kopię plików|Зберегти копію файлів"),lambda:self.export(True),True)
        events = page("Historia zmian|Історія змін","clock")
        events.addWidget(named(t("Historia zmian|Історія змін"),"title"))
        self.log = table([t(k) for k in ("Data i godzina|Дата й час","Użytkownik|Користувач","Czynność|Дія","Dokument|Документ")])
        events.addWidget(self.log)
        if not demo:
            self.log.doubleClicked.connect(self.audit)
            button(line(events),t("Porównaj zmiany|Порівняти зміни"),self.audit)
        if not demo:
            skipped=page("Pominięte PDF|Пропущені PDF","invoice")
            self.skipped_index=self.tabs.count()-1
            header=line(skipped)
            header.addWidget(named(t("Pominięte PDF na tym komputerze|Пропущені PDF на цьому комп’ютері"),"title"))
            header.addStretch()
            button(header,t("Otwórz PDF|Відкрити PDF"),self.preview_skipped,True)
            self.skipped=table([t(k) for k in ("Powód|Причина","Numer|Номер","Plik|Файл","Strony|Сторінки","Sesja|Сеанс")])
            self.skipped.setSelectionMode(W.QAbstractItemView.SingleSelection)
            self.skipped.doubleClicked.connect(self.preview_skipped)
            skipped.addWidget(self.skipped)
            self.skipped_rows=[]
            from .management import Analytics, Admin
            self.analytics=Analytics(self,page("Analityka|Аналітика","clock"))
            self.analytics_index=self.tabs.count()-1
            if client.role=="admin":
                self.admin=Admin(self,page("Administracja|Адміністрування","edit"))
            self.tabs.currentChanged.connect(self.open_tab)
        bar = line(box)
        bar.setContentsMargins(22,8,22,12)
        self.info = named("","muted")
        bar.addWidget(self.info,1)
        if demo:
            button(bar,t("Rozpocznij od nowa|Почати спочатку"),self.reset_demo).setObjectName("link")
        if not demo:
            button(bar,t("Zmień firmę|Змінити фірму"),self.switch_company)
            self.history_button = button(bar,"",self.pick_history)
            self.history_caption()
        self.reload = button(bar,t("Odśwież|Оновити"),self.refresh)
        self.reload.setVisible(not demo)
        button(bar,t("Zamknij|Закрити" if demo else "Wróć|Назад"),self.reject)
        self.search.textChanged.connect(self.render)
        self.invoices.itemSelectionChanged.connect(self.details)
        self.invoices.doubleClicked.connect(lambda:self.open(False) if self.edit.isEnabled() else self.show_pdf())
        self.find.textChanged.connect(self.contacts)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        if not demo:
            self.timer.start(20000)
        self.refresh()

    def sign_out(self):
        if not self.worker:
            self.signing_out=True
            self.reject()

    def preview_skipped(self):
        i=self.skipped.currentRow()
        if i<0 or self.worker:
            return
        row=self.skipped_rows[i]
        if not row["path"] or not row["digest"]:
            return self.info.setText(self.t("no_pdf"))
        self.attachments[row["digest"]]=row["path"]
        try:
            open_pdf(self,dict(digest=row["digest"],fields=dict(fields=dict(number=row["number"] or row["name"]))))
        finally:
            self.attachments.pop(row["digest"],None)

    def open_tab(self,index):
        if index==self.skipped_index:
            self.skipped_rows=list(storage.alerts(getattr(self.host,"root",None),self.firm))
            populate(self.skipped,[(self.t(r["reason"]),r["number"] or "—",r["name"],
                    ", ".join(map(str,r["pages"])),r["session"]) for r in self.skipped_rows])
            self.skipped.selectRow(0)
            return
        if index==self.analytics_index:
            self.analytics.refresh()
        elif index>self.analytics_index:
            self.admin.refresh()

    def audit(self):
        i=self.log.currentRow()
        if self.worker or i<0:
            return
        event=self.data["events"][i]
        t=self.t
        def show(result):
            diff=result[0].get("changes") if result else None
            if not diff:
                return self.info.setText(t("Brak zmian pól w tym zdarzeniu|Ця подія не містить змін полів"))
            a,b=diff.get("before") or {},diff.get("after") or {}
            rows=[]
            def compare(left,right,prefix=""):
                if left==right:
                    return
                if isinstance(left,dict) or isinstance(right,dict):
                    left=left if isinstance(left,dict) else {}
                    right=right if isinstance(right,dict) else {}
                    for key in sorted(left.keys()|right.keys()):
                        if key not in ("ocrEvidence","ocrReview","personRef","party","fieldsUnused"):
                            compare(left.get(key),right.get(key),prefix+("" if key=="fields" else t(key)+" "))
                elif isinstance(left,list) or isinstance(right,list):
                    left,right=left or [],right or []
                    for j in range(max(len(left),len(right))):
                        compare(left[j] if j<len(left) else None,right[j] if j<len(right) else None,prefix+str(j+1)+" ")
                else:
                    rows.append((prefix,left if left is not None else "—",right if right is not None else "—"))
            compare(a,b)
            compare(diff.get("priorApproval"),diff.get("approval"),t("Dekret|Проводка")+" ")
            dlg=W.QDialog(self)
            dlg.resize(950,620)
            dlg.setWindowTitle(t("Historia zmian|Історія змін")+" · "+stamp(event["created_at"]))
            view=table([t("Pole|Поле"),t("Przed|Було"),t("Po|Стало")])
            W.QVBoxLayout(dlg).addWidget(view)
            populate(view,rows)
            dlg.exec()
        self.run(lambda:self.client.scoped(self.firm,"audit_log","changes","id","&id=eq."+str(event["id"])),show)

    def switch_company(self):
        if self.worker:
            return
        firms = [c for c in self.client.firms if c["id"] not in getattr(self.client,"hidden",())]
        names = [c["name"]+" · "+c["nip"]+" · "+str(c["year"]) for c in firms]
        if names:
            name,ok=W.QInputDialog.getItem(self,"InvoiceImport",self.t("Firma|Фірма"),names,0,False)
            if ok:
                self.switch_to=firms[names.index(name)]
                self.reject()

    def resume_session(self):
        if self.worker:
            return
        homes=sorted((p.parent for p in storage.runs(self.host.root,self.firm).glob("*/input.json")),reverse=True)
        if not homes:
            return self.info.setText(self.t("Brak zapisanych sesji|Немає збережених сеансів"))
        labels = [p.name+"  ·  "+next((x.name for x in (p/"Oryginały").glob("*.pdf")),"") for p in homes]
        value,ok=W.QInputDialog.getItem(self,"InvoiceImport",self.t("Sesja PDF|Сеанс PDF"),labels,0,False)
        if ok:
            self.resume=homes[labels.index(value)]
            self.timer.stop()
            self.accept()

    def edit_card(self):
        i=self.directory.currentRow()
        if self.worker or i<0:
            return
        card=self.cards[self.contact_ids[i]]
        dlg=W.QDialog(self)
        dlg.setWindowTitle(card["name"])
        layout=W.QFormLayout(dlg)
        edits={}
        for key,field in shared.ADDRESS.items():
            if field:
                edits[field]=W.QLineEdit(str(card["address"].get(field) or ""))
                layout.addRow(self.t("seller"+key.capitalize()),edits[field])
        btn=W.QPushButton(self.t("Zapisz w kartotece|Зберегти в довіднику"))
        btn.clicked.connect(dlg.accept)
        layout.addRow(btn)
        if dlg.exec():
            details={k:e.text().strip() for k,e in edits.items()}
            self.run(lambda:self.client.edit_address(self.firm,card,details),lambda _:self.refresh())

    def record_result(self):
        i=self.batches.currentRow()
        if i<0 or self.worker:
            return
        batch=self.data["batches"][i]
        rows=[self.by_id[r["id"]] for r in batch["manifest"] if r["id"] not in batch.get("results",{})]
        if not rows:
            return self.info.setText(self.t("Wszystkie wyniki zapisane|Усі результати записано"))
        names=[r["fields"]["fields"]["number"]+" · "+r["fields"]["fields"]["seller"] for r in rows]
        title=self.t("Wynik importu w Symfonii|Результат імпорту в Symfonia")
        name,ok=W.QInputDialog.getItem(self,title,self.t("Dokument|Документ"),names,0,False)
        if not ok:
            return
        row=rows[names.index(name)]
        options=[self.t("Nieznany · pozostaw blokadę|Невідомий · залишити заблокованим"),self.t("accepted"),self.t("rejected")]
        result,ok=W.QInputDialog.getItem(self,title,name,options,0,False)
        if not ok or result==options[0]:
            return
        decision="accepted" if result==options[1] else "rejected"
        reason=""
        if decision=="rejected":
            reason,ok=W.QInputDialog.getText(self,title,self.t("Powód odrzucenia. Faktura wróci do kolejki.|Причина відмови. Фактура повернеться в чергу."))
            if not ok or not reason.strip():
                return
        if W.QMessageBox.question(self,title,name+"\n"+result+"?",W.QMessageBox.Yes|W.QMessageBox.No,W.QMessageBox.No)==W.QMessageBox.Yes:
            self.run(lambda:self.client.outcome(self.firm,row,decision,reason),lambda _:self.refresh())

    def listed(self,row):
        return not self.demo and quick.identity(row["fields"]["fields"]) in self.host.history_keys

    def history_caption(self):
        self.history_button.setText(self.t("Lista Symfonii · CSV|Список Symfonia · CSV")+f" ({len(self.host.history_keys)})  "+getattr(self.host,"history_date",""))

    def pick_history(self):
        if self.worker:
            return
        paths,_ = W.QFileDialog.getOpenFileNames(self,"Symfonia","","CSV (*.csv)")
        if not paths:
            return
        try:
            keys = set().union(*(quick.read_history(p,self.firm) for p in paths))
        except (ValueError,OSError,csv.Error):
            return self.host.warn(
                "Sprawdź firmę, rok i CSV (NIP firmy;NIP sprzedawcy;Numer faktury;Data wystawienia)|Перевірте фірму, рік і CSV (NIP firmy;NIP sprzedawcy;Numer faktury;Data wystawienia)")
        try:
            keys,self.host.history_date=storage.csv_history(self.host.root,self.firm,keys)
        except (OSError,ValueError):
            return self.host.warn("Sprawdź folder roboczy|Перевірте робочу папку")
        self.host.history_keys.update(keys)
        session = self.host.session
        if session and session.scope.get("selected"):
            session.matches = quick.match_rows(session,session.register)
        self.history_caption()
        self.render()

    def pick_folder(self):
        from pathlib import Path
        folder = W.QFileDialog.getExistingDirectory(self,"PDF")
        if not folder:
            return
        try:
            paths = [p for p in Path(folder).iterdir() if p.suffix.lower()==".pdf" and p.is_file() and not p.is_symlink()]
        except OSError:
            return self.info.setText(self.t("Brak dostępu do folderu|Немає доступу до папки"))
        if not paths:
            return self.info.setText(self.t("Brak PDF w tym folderze|У цій папці немає PDF"))
        self.pick_pdf(paths)

    def pick_pdf(self,paths=None):
        if self.worker or self.demo or self.client.role not in ("admin","manager","accountant"):
            return
        if paths is None:
            paths,_ = W.QFileDialog.getOpenFileNames(self,self.t("Wybierz faktury|Виберіть фактури"),"","PDF (*.pdf)")
        if paths:
            self.selected_pdfs = paths
            self.timer.stop()
            self.accept()

    def dragEnterEvent(self,event):
        urls = event.mimeData().urls()
        if urls and all(u.isLocalFile() and u.toLocalFile().lower().endswith(".pdf") for u in urls):
            event.acceptProposedAction()

    def dropEvent(self,event):
        self.pick_pdf([u.toLocalFile() for u in event.mimeData().urls()])
        event.acceptProposedAction()

    def clear_filters(self):
        for combo in (self.kind,self.direction,self.filter,self.period):
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)
        self.search.clear()
        self.render()

    def reset_demo(self):
        if self.worker:
            return
        from .demo import Demo
        if W.QMessageBox.question(self,"DEMO",self.t("Zacząć od nowa? Pliki TXT pozostaną na dysku.|Почати спочатку? Файли TXT залишаться на диску."),
                W.QMessageBox.Yes|W.QMessageBox.No,W.QMessageBox.No)==W.QMessageBox.Yes:
            self.host.sandbox = self.client = Demo()
            self.firm = self.client.firm
            self.drafts.clear()
            self.tabs.setCurrentIndex(0)
            self.clear_filters()
            self.find.clear()
            self.refresh()

    def reject(self):
        if not self.worker:
            self.timer.stop()
            super().reject()

    def run(self,fn,done,quiet=False):
        if self.worker:
            return
        if not quiet:
            self.info.setText(self.t("Synchronizacja…|Синхронізація…"))
            self.tabs.setEnabled(False)
        self.reload.setEnabled(False)
        self.worker = Task(fn)
        self.done_callback = done
        self.worker.finished.connect(self.finish)
        self.worker.start()

    def finish(self):
        done,self.done_callback = self.done_callback,None
        result = self.worker.result
        self.worker.deleteLater()
        self.worker = None
        self.reload.setEnabled(True)
        self.tabs.setEnabled(bool(self.data))
        if isinstance(result,Exception):
            key = str(result)
            if key in ("stale","duplicate","card_conflict"):
                msg = "Konflikt wersji lub duplikat. Odśwież kolejkę.|Конфлікт версій або дубль. Оновіть чергу."
            elif key in ("ambiguous_id","id_history_required","role","model","limit","missing_key","request"):
                msg = key
            elif key=="ksef":
                msg = "Sprawdź format numeru KSeF|Звірте формат номера KSeF"
            elif key=="login":
                msg = "Zaloguj się ponownie|Увійдіть знову"
                self.timer.stop()
            elif key=="exists":
                msg = "Kopia już istnieje|Копія вже існує"
            else:
                msg = "Błąd. Sprawdź dostęp, dane i historię eksportu przed ponowieniem.|Помилка. Перед повтором перевірте доступ, дані й історію експорту."
            self.info.setText(self.t(msg))
            return
        self.info.clear()
        done(result)

    def poll(self):
        if (not self.demo and self.tabs.currentIndex()>=self.skipped_index) or self.worker or not self.data or self.modal or W.QApplication.activeModalWidget() not in (None,self):
            return
        def signature(rows):
            return sorted((r["id"],r["revision"],r["batch_id"]) for r in rows)
        def compare(heads):
            if not self.demo and getattr(self.host,"root",None):
                keys,stamp=storage.csv_history(self.host.root,self.firm)
                if keys!=self.host.history_keys:
                    self.host.history_keys.update(keys)
                    self.host.history_date=stamp
                    self.history_caption()
                    self.render()
            if signature(heads)!=signature(self.data["rows"]):
                self.refresh()
        def poll_state():
            heads=self.client.heads(self.firm)
            events=self.client.call("/rest/v1/audit_log?company_id=eq."+self.firm["id"]+"&select=id&order=id.desc&limit=1")
            return heads,events
        def checked(result):
            heads,events=result
            if events and events[0]["id"]!=next((e.get("id") for e in self.data["events"]),None):
                self.refresh()
            else:
                compare(heads)
        self.run(poll_state,checked,True)

    def refresh(self):
        if not self.demo and self.tabs.currentIndex()>=self.skipped_index:
            return self.open_tab(self.tabs.currentIndex())
        self.run(lambda:self.client.workspace(self.firm),self.display)

    def display(self,data):
        t = self.t
        self.data = data
        self.tabs.setEnabled(True)
        self.cards = {c["id"]:c for c in data["cards"]}
        self.ids = {r["contractor_id"]:r["txt_id"] for r in data["ids"]}
        rows = data["rows"]
        names = {r["id"]:r["fields"]["fields"]["number"] for r in rows}
        self.by_id = {r["id"]:r for r in rows}
        self.render()
        self.contacts()
        self.exports = []
        history = []
        for batch in data["batches"]:
            groups = {}
            for ref in batch["manifest"]:
                row = self.by_id.get(ref["id"])
                if row:
                    route,_ = shared.direction(self.firm,row["fields"]["fields"])
                    groups.setdefault(FILES[route],[]).append(names[row["id"]])
            self.exports.append(groups)
            history.append((stamp(batch["created_at"]),", ".join(groups),
                            ", ".join(names.get(m["id"],"?") for m in batch["manifest"]),"FK-"+batch["id"]))
        self.batches.blockSignals(True)
        populate(self.batches,history)
        self.batches.blockSignals(False)
        self.file_list.setText(t("Nie utworzono jeszcze plików.|Файлів для імпорту ще немає."))
        self.recover.setEnabled(bool(data["batches"]) and (self.demo or self.client.profile["export"]))
        self.batches.selectRow(0)
        self.describe_files()
        events = []
        for e in data["events"]:
            key,_,rest = e["event"].partition(":")
            ref,_,version = rest.partition(":")
            title = {"invoice":"Zapisano fakturę|Збережено фактуру","address":"Zmieniono adres|Змінено адресу","revision":"Zmieniono dane|Змінено дані","accepted":"accepted","rejected":"rejected","f211":"Rejestr ID|Реєстр ID","approve_invoice":"Zatwierdzono fakturę|Затверджено фактуру","issue_batch":"Utworzono pliki|Створено файли","assigned":"Przydzielono firmę|Призначено фірму","initial_import":"Import danych|Імпорт даних"}.get(key,key)
            events.append((stamp(e["created_at"]),"DEMO" if self.demo else e["actor"][:8],t(title),names.get(ref,ref[:12])+(" · v"+version if version else "")))
        populate(self.log,events)
        self.info.setText(t("Tryb demonstracyjny   ·   Dane przykładowe, bez połączenia z bazą|Демонстраційний режим   ·   Приклади без підключення до бази") if self.demo
                          else "Supabase   ·   "+datetime.now().strftime("%H:%M:%S")+"   /   "+t("Co 20 s · FK tylko z CSV|Кожні 20 с · FK лише з CSV"))

    def describe_files(self):
        i = self.batches.currentRow()
        if 0<=i<len(self.exports):
            self.recover.setEnabled((self.demo or self.client.profile["export"]) and not self.data["batches"][i].get("results"))
            self.file_list.setText("\n".join(f"{filename}     ·     {', '.join(numbers)}"
                                             for filename,numbers in self.exports[i].items()))

    def contacts(self):
        if not self.data:
            return
        t = self.t
        query = self.find.text().casefold().strip()
        rows = []
        for c in self.cards.values():
            a = shared.address(c)
            state = t("Aktywna|Активна" if c["active"] else "Nieaktywna|Неактивна")
            if "needsReview" in c["address"]:
                state = t("review")
            addr = " ".join(a[k] for k in ("street","house","unit","postalCode","city"))
            values = [c["name"],c["nip"] or "—",addr,str(c["fk_position"] or "—"),str(self.ids.get(c["id"],"—")),state]
            if query in " ".join(values).casefold():
                rows.append((values,c["id"]))
        rows.sort()
        self.contact_ids=[x[1] for x in rows]
        populate(self.directory,[x[0] for x in rows])

    def render(self):
        if not self.data:
            return
        t = self.t
        current = self.invoices.currentRow()
        previous = self.visible[current]["id"] if 0<=current<len(self.visible) else None
        values = []
        self.visible = []
        for r in self.data["rows"]:
            f = r["fields"]["fields"]
            state = shared.state(r)
            if self.filter.currentData() and self.filter.currentData()!=state:
                continue
            if self.period.currentIndex() and not f["issue"].startswith(self.period.currentText()):
                continue
            try:
                route,tax = shared.direction(self.firm,f)
            except ValueError:
                route,tax = "invalid_nip",""
            kind = f.get("kind","other")
            if self.direction.currentData() and route!=self.direction.currentData():
                continue
            if self.kind.currentData() and kind!=self.kind.currentData():
                continue
            name = self.cards.get(r["contractor_id"],{}).get("name") or tax or t("Osoba fizyczna|Фізособа")
            if self.search.text().casefold().strip() not in " ".join([f["number"],name,tax,f.get("ksef","")]).casefold():
                continue
            self.visible.append(r)
            date = ".".join(reversed(f["issue"].split("-")))
            values.append((f["number"],date,t(route),t(KINDS.get(kind,KINDS["other"])),name,
                           money(f.get("gross"),f.get("currency","")),t(STATES[state])))
        self.count.setText(f'  {len(values)} / {len(self.data["rows"])}' if len(values)!=len(self.data["rows"]) else f"  {len(values)}")
        self.reset.setEnabled(bool(self.search.text() or any(c.currentIndex() for c in (self.direction,self.kind,self.period,self.filter))))
        states = [shared.state(x) for x in self.visible]
        for widget,state in zip(self.metrics,("review","draft","ready","issued")):
            widget.setText(f"{t(STATES[state])}  {states.count(state)}")
        self.invoices.blockSignals(True)
        populate(self.invoices,values)
        for i,r in enumerate(self.visible):
            state = shared.state(r)
            self.invoices.item(i,5).setTextAlignment(Qt.AlignRight|Qt.AlignVCenter)
            obj = self.invoices.item(i,0)
            font = obj.font()
            font.setWeight(font.Weight.DemiBold)
            obj.setFont(font)
            obj.setToolTip(f'{obj.text()}    ·    v{r["revision"]}    ·    {stamp(r["changed_at"])}')
            cell = W.QWidget()
            cell.setAttribute(Qt.WA_TransparentForMouseEvents)
            cell.setStyleSheet("QWidget#cell {background:transparent}")
            cell.setObjectName("cell")
            badge = W.QHBoxLayout(cell)
            badge.setContentsMargins(0,0,0,0)
            if self.listed(r):
                badge.addWidget(status_badge("Symfonia · CSV","review"),0,Qt.AlignCenter)
            else:
                badge.addWidget(status_badge(t(STATES[state]),state),0,Qt.AlignCenter)
            self.invoices.item(i,6).setText("")
            self.invoices.setCellWidget(i,6,cell)
        self.invoices.selectRow(next((i for i,r in enumerate(self.visible) if r["id"]==previous),0))
        self.invoices.blockSignals(False)
        self.details()

    def selected(self):
        return [self.visible[i.row()] for i in self.invoices.selectionModel().selectedRows()]

    def details(self):
        t = self.t
        selected = self.selected()
        r = selected[0] if len(selected)==1 else None
        editable = bool(r and not r["batch_id"] and self.client.role in ("admin","manager","accountant"))
        self.pdf_button.setEnabled(bool(r))
        self.edit.setEnabled(editable)
        self.book.setEnabled(editable and (self.demo or self.client.profile["approve"]) and r["fields"]["checked"] and not r["fields"]["decision"]
                             and r["fields"]["fields"].get("kind") in ("invoice","advance"))
        self.issue.setEnabled((self.demo or self.client.profile["export"]) and bool(selected) and all(shared.state(x)=="ready" and not self.listed(x) for x in selected)
                              and self.client.role in ("admin","manager","accountant"))
        self.all_ready.setEnabled(any(shared.state(x)=="ready" and not self.listed(x) for x in self.visible))
        self.selected_count.setText(t("Zaznaczono|Вибрано")+f"  {len(selected)}")
        self.amounts.clear()
        self.subject.clear()
        if r:
            f = r["fields"]["fields"]
            a = r["approval"] or {}
            detail = "   ·   ".join(str(x.get("description","")) for x in f.get("items",[])[:2])
            self.subject.setText(f["number"]+"     "+detail[:62])
            self.amounts.setText("     ".join(t(k)+"  "+money(f.get(k),f.get("currency","")) for k in ("net","vat","gross")))
            if self.listed(r):
                self.detail.setText(t("symfonia_match"))
            elif a:
                self.detail.setText(entries(t,a["postings"],compact=True))
            elif r["fields"]["decision"]:
                self.detail.setText(r["fields"]["reason"] or t(STATES[r["fields"]["decision"]]))
            elif f.get("kind") not in ("invoice","advance"):
                self.detail.setText(t("Dokument poza eksportem do Symfonii.|Цей документ не експортується в Symfonia."))
            elif self.book.isEnabled():
                self.detail.setText(t("Sprawdź dane kontrahenta i wybierz konta księgowe.|Перевірте дані контрагента й виберіть рахунки обліку."))
            else:
                self.detail.setText(t("Otwórz fakturę i potwierdź zgodność z oryginałem.|Відкрийте фактуру й підтвердьте відповідність оригіналу."))
        elif not self.visible:
            self.detail.setText(t("Brak wyników. Zmień filtry lub otwórz folder PDF.|Нічого не знайдено. Змініть фільтри або відкрийте папку PDF."))
        else:
            self.detail.setText(t("Wybrano faktury|Вибрано фактур")+f"   {len(selected)}")

    def select_ready(self):
        self.invoices.blockSignals(True)
        self.invoices.setSelectionMode(W.QAbstractItemView.MultiSelection)
        self.invoices.clearSelection()
        for i,r in enumerate(self.visible):
            if shared.state(r)=="ready" and not self.listed(r):
                self.invoices.selectRow(i)
        self.invoices.setSelectionMode(W.QAbstractItemView.ExtendedSelection)
        self.invoices.blockSignals(False)
        self.details()

    def show_pdf(self):
        rows = self.selected()
        if len(rows)==1 and not self.worker:
            self.modal = True
            try:
                open_pdf(self,rows[0])
            finally:
                self.modal = False

    def open(self,book):
        if self.worker:
            return
        row, = self.selected()
        self.modal = True
        try:
            key = row["id"],row["revision"],book
            dialog = self.drafts.pop(key,None) or (Booking if book else Edit)(self,row)
            if dialog.exec():
                self.drafts[key] = dialog
                if book:
                    fn = lambda:self.client.approve(self.firm,row,dialog.choice)
                else:
                    def fn():
                        saved=self.client.save_invoice(self.firm,dialog.result_row,row["revision"])
                        if not self.demo:
                            event=dict(digest=row["digest"],kind=dialog.result_row["fields"].get("kind","other"),
                                       direction=shared.direction(self.firm,dialog.result_row["fields"])[0])
                            events=[]
                            if dialog.result_row["fields"]!=row["fields"]["fields"]:
                                events.append(dict(event,action="edit"))
                            if dialog.result_row["decision"]=="duplicate":
                                events.append(dict(event,action="duplicate"))
                            self.client.events(self.firm,events)
                        return saved
                def saved(_):
                    self.drafts.pop(key).deleteLater()
                    self.refresh()
                self.run(fn,saved)
            else:
                dialog.deleteLater()
        except (ValueError,TypeError,KeyError):
            self.info.setText(self.t("fields"))
        finally:
            self.modal = False

    def export(self,copy=False):
        if self.worker:
            return
        if not self.demo and not self.client.profile["export"]:
            return self.host.warn("role")
        t = self.t
        self.modal = True
        try:
            batch = None
            if not self.demo:
                self.host.history_keys.update(storage.csv_history(self.host.root,self.firm)[0])
            if copy:
                if self.batches.currentRow()<0:
                    return
                batch = self.data["batches"][self.batches.currentRow()]
                if batch.get("results"):
                    return
                rows = [self.by_id[x["id"]] for x in batch["manifest"]]
            else:
                rows = self.selected()
                if any(self.listed(r) for r in rows):
                    return self.host.warn("symfonia_match")
            numbers = [r["fields"]["fields"]["number"] for r in rows]
            message = (self.firm["name"]+"   /   "+self.firm["nip"]+"   /   "+str(self.firm["year"])+"\n"
                       +t("Wybrane|Вибрано")+f'   {len(rows)} / {len(self.data["rows"])}\n'+", ".join(numbers[:12])
                       +"\n"+t("Sprawdź bazę FK i bufor. Historia obejmuje wyłącznie wczytane CSV. Nie importuj ponownie.|Звірте базу FK та буфер. Історія обмежена завантаженими CSV. Не імпортуйте повторно."))
            if W.QMessageBox.question(self,t("Pliki do importu|Файли для імпорту"),message,W.QMessageBox.Yes|W.QMessageBox.No,W.QMessageBox.No)!=W.QMessageBox.Yes:
                return
            folder = storage.exports(self.host.root,self.firm,rows) if not self.demo else W.QFileDialog.getExistingDirectory(self,"TXT")
            if folder:
                def done(path):
                    W.QMessageBox.information(self,t("Zapisano pliki|Файли збережено"),"  ·  ".join(p.name for p in path.glob("*.TXT"))+"\n\n"+str(path))
                    self.refresh()
                self.run(lambda:shared.export(self.client,self.firm,self.data,rows,folder,batch=batch),done)
        except OSError:
            self.host.warn("Sprawdź zapis w folderze roboczym|Перевірте запис у робочу папку")
        except KeyError:
            self.refresh()
        finally:
            self.modal = False
