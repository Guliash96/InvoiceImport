"""Run with python -m invoice_import.window. Local review and shared workspace."""
from pathlib import Path
import json
import sys
import sqlite3
import pymupdf as pdf
from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt, QThread, Signal, QSettings
from PySide6.QtGui import QPixmap

from . import gemini, intake, registry, preferences, storage, quick
from . import choices
from .domain import nip, year_bounds
from .labels import label
from .review import Review

TABLES = {"items": ("description", "net", "vat", "gross", "rate", "quantity", "unit", "unitPrice", "category", "supply"),
          "vatGroups": ("rate", "net", "vat", "gross"), "split": ("account", "amount")}


class Task(QThread):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.result = None

    def run(self):
        try:
            self.result = self.fn()
        except Exception as exc:
            self.result = exc


class Window(W.QMainWindow):
    progress = Signal(str)
    def __init__(self, language, db=None, reference_files=None):
        super().__init__()
        self.language, self.db = language, db
        self.reference_files = reference_files
        self.root = None
        self.history_date = ""
        self.history_keys = set()
        self.cloud=None
        self.session = self.worker = self.index = None
        self.show_foreign = False
        self.texts, self.combos = [], []
        self.pending = {}
        self.baseline = None
        self.zoom = 1
        self.setWindowTitle("InvoiceImport")
        self.resize(1380, 880)
        from .theme import STYLE
        self.setStyleSheet("""
            QWidget {font: 10pt 'Segoe UI'; color:#163449; background:#f5f7fb}
            QListWidget::item {padding:9px;border-bottom:1px solid #e6edf2}
            QListWidget::item:selected {background:#e1eeff;color:#113763}
        """+STYLE)
        root = W.QWidget()
        self.stack = W.QStackedWidget()
        self.setCentralWidget(self.stack)
        self.stack.addWidget(root)
        self.queue_page = None
        layout = W.QVBoxLayout(root)
        top = self.line(layout)
        title = W.QLabel("InvoiceImport")
        title.setStyleSheet("font: bold 16pt 'Segoe UI'; color:#103e78")
        top.addWidget(title)
        self.inputs = []
        for key, width in [("Operator|Оператор",130), ("NIP",120), ("Rok|Рік",65)]:

            edit = W.QLineEdit()
            edit.setMaximumWidth(width)
            self.inputs.append(edit)
            edit.hide()
            edit.textChanged.connect(self.change_scope)
        self.actor, self.owner, self.year = self.inputs
        self.firm_button = self.button(top, "Firmy|Фірми", self.companies)
        self.folder_button = self.button(top, "Otwórz folder PDF|Відкрити папку PDF", self.open_folder, True)
        self.button(top,"Ustawienia|Налаштування",self.settings)
        top.addStretch()
        self.button(top, "Pomoc|Довідка", self.help)
        self.button(top, "PL / UA", self.toggle)
        self.account=W.QLabel()
        top.addWidget(self.account)
        self.sign_out=self.button(top,"Wyloguj|Вийти",self.logout)
        top = self.line(layout)
        self.export_batch=self.button(top,"Eksport TXT|Експорт TXT",self.export_recognized,True)
        self.report_button = self.button(top, "Raport|Звіт", self.report)
        self.files_button = self.button(top, "Pliki do importu|Файли для імпорту", self.delivery)
        self.stats_button = self.button(top, "Statystyki|Статистика", self.statistics)
        self.stats_button.hide()
        top.addStretch()
        self.banner = W.QLabel()
        self.progress.connect(self.banner.setText)
        self.banner.setStyleSheet("background:#103e78;color:white;padding:10px;border-radius:6px")
        self.banner.setWordWrap(True)
        self.banner.setTextFormat(Qt.PlainText)
        layout.addWidget(self.banner)
        sync=top
        self.cloud_buttons=[self.button(sync,"Lista faktur|Список фактур",self.workspace,True),
                            self.button(sync,"Pobierz z bazy|Завантажити з бази",lambda:self.sync_invoice(False)),
                            self.button(sync,"Ponów zapis|Повторити запис",lambda:self.sync_invoice(True)),
                            self.sign_out]
        for button in self.cloud_buttons:
            button.hide()
        self.welcome = W.QWidget()
        intro = W.QVBoxLayout(self.welcome)
        intro.addStretch()
        row = self.line(intro)
        row.addStretch()
        panel = W.QFrame()
        panel.setObjectName("panel")
        panel.setMaximumWidth(660)
        row.addWidget(panel,1)
        row.addStretch()
        welcome = W.QVBoxLayout(panel)
        welcome.setContentsMargins(36,30,36,32)
        welcome.setSpacing(16)
        heading = self.title("Przygotuj faktury do importu|Підготовка фактур до імпорту")
        heading.setObjectName("title")
        welcome.addWidget(heading)
        self.guide = W.QLabel()
        self.guide.setWordWrap(True)
        self.guide.setTextFormat(Qt.PlainText)
        welcome.addWidget(self.guide)
        actions = self.line(welcome)
        self.start_cloud = self.button(actions,"Zaloguj się i wybierz firmę|Увійти й вибрати фірму",self.companies,True)
        self.start_queue = self.button(actions,"Lista faktur|Список фактур",self.workspace,True)

        intro.addStretch()
        layout.addWidget(self.welcome,1)
        panes = self.panes = W.QSplitter()
        layout.addWidget(panes, 1)
        def pane():
            widget = W.QWidget()
            panes.addWidget(widget)
            box = W.QVBoxLayout(widget)
            box.setContentsMargins(2, 4, 2, 2)
            return box
        queue = pane()
        self.filter = self.combo(["review", "Wszystkie statusy|Усі статуси", "draft", "defer", "duplicate", "exclude", "proforma"])
        self.filter.addItem(self.t("anomalies"),"anomalies")
        queue.addWidget(self.filter)
        self.route_filter = self.combo(["Zakup i sprzedaż|Закупівлі й продажі","purchase","sale"])
        self.kind_filter = self.combo(["Wszystkie typy|Усі типи документів","invoice","advance","correction","proforma","statement","other"])
        for selector in (self.route_filter,self.kind_filter):
            queue.addWidget(selector)
            selector.currentIndexChanged.connect(self.refresh)
        self.foreign_button = self.button(queue, "", self.toggle_foreign)
        self.foreign_button.hide()
        self.queue = W.QListWidget()
        queue.addWidget(self.queue)
        self.queue.currentRowChanged.connect(self.select)
        self.filter.currentIndexChanged.connect(self.refresh)
        left = pane()
        nav = self.line(left)
        self.button(nav, "‹", lambda: self.draw(-1))
        self.counter = W.QLabel()
        self.counter.setMinimumWidth(44)
        nav.addWidget(self.counter)
        self.button(nav, "›", lambda: self.draw(1))
        nav.addStretch()
        self.button(nav, "−", lambda: self.draw(scale=0.8))
        self.button(nav, "Dopasuj do szerokości|За шириною", lambda: self.draw(scale=1/self.zoom))
        self.button(nav, "+", lambda: self.draw(scale=1.25))
        self.button(nav, "Podziel PDF|Розділити PDF", self.resplit)
        self.scroll = W.QScrollArea()
        self.scroll.setAlignment(Qt.AlignCenter)
        self.preview = W.QLabel()
        self.scroll.setWidget(self.preview)
        left.addWidget(self.scroll)
        frame = pane()
        self.editor = frame.parentWidget()
        self.editor.setObjectName("editor")
        editor_scroll = W.QScrollArea()
        editor_scroll.setWidgetResizable(True)
        editor_scroll.setFrameShape(W.QFrame.NoFrame)
        frame.addWidget(editor_scroll)
        body = W.QWidget()
        editor_scroll.setWidget(body)
        right = W.QVBoxLayout(body)
        right.setContentsMargins(2,0,2,0)
        self.alert = W.QLabel()
        self.alert.setWordWrap(True)
        self.alert.setTextFormat(Qt.PlainText)
        self.alert.setStyleSheet("background:#fff1d7;color:#764413;padding:8px;border-radius:6px")
        right.addWidget(self.alert)
        self.kind = self.combo(["invoice","advance","correction","proforma","statement","other"])
        right.addWidget(self.kind)
        grid = W.QGridLayout()
        right.addLayout(grid)
        self.edits = {}
        for j,key in enumerate(gemini.FIELDS):
            edit = self.edits[key] = choices.Select(key,self.t) if key in choices.CHOICES else W.QLineEdit()
            grid.addWidget(self.title(key), j//4*2, j%4)
            grid.addWidget(edit, j//4*2+1, j%4)
        self.tabs = W.QTabWidget()
        self.tables = {}
        for key, columns in TABLES.items():
            table = W.QTableWidget(0,len(columns))
            if key=="items":
                table.horizontalHeader().setSectionResizeMode(W.QHeaderView.Interactive)
                for col,width in enumerate((220,76,68,76,58,75,60,80,120)):
                    table.setColumnWidth(col,width)
                table.setHorizontalScrollMode(W.QAbstractItemView.ScrollPerPixel)
            else:
                table.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
            choices.install(table,columns,self.t)
            self.tables[key] = table
            self.tabs.addTab(table,"")
        trade = W.QWidget()
        grid = W.QGridLayout(trade)
        for j,key in enumerate(gemini.TRADE):
            edit = self.edits[key] = choices.Select(key,self.t) if key in choices.CHOICES else W.QLineEdit()
            grid.addWidget(self.title(key), j//2*2, j%2)
            grid.addWidget(edit, j//2*2+1, j%2)

        tax_scroll = W.QScrollArea()
        tax_scroll.setWidgetResizable(True)
        tax_scroll.setWidget(trade)
        self.tabs.addTab(tax_scroll,"")
        more = W.QWidget()
        grid = W.QGridLayout(more)
        for j,key in enumerate(gemini.EXTRA):
            edit = self.edits[key] = choices.Select(key,self.t) if key in choices.CHOICES else W.QLineEdit()
            grid.addWidget(self.title(key),j//3*2,j%3)
            grid.addWidget(edit,j//3*2+1,j%3)
        scroll = W.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(more)
        self.tabs.addTab(scroll,"")
        self.tabs.setMinimumHeight(180)
        self.tabs.setSizePolicy(W.QSizePolicy.Expanding,W.QSizePolicy.Ignored)
        right.addWidget(self.tabs, 1)
        from .booking_ui import recalculate
        recalculate(self.tables["items"],TABLES["items"])
        self.example = W.QLabel()
        self.example.setTextFormat(Qt.PlainText)
        self.example.setWordWrap(True)
        self.example.setStyleSheet("background:#dceeea;color:#104542;padding:7px;border-radius:6px")
        right.addWidget(self.example)
        row = self.line(right)
        self.button(row, "+ Dodaj wiersz|+ Додати рядок", self.add_row)
        self.button(row, "Usuń wiersz|Видалити рядок", self.remove_row)
        self.recognize_button = self.button(row, "Odczytaj PDF · Gemini|Розпізнати PDF · Gemini", self.recognize)
        self.check = W.QCheckBox()
        self.texts.append((self.check,"Sprawdzono źródło i komplet stron|Джерело й повноту сторінок перевірено"))
        right.addWidget(self.check)
        self.reason = W.QLineEdit()
        right.addWidget(self.reason)
        row = self.line(right)
        for action in ("defer","duplicate","exclude"):
            self.button(row, action, lambda a=action:self.save(a))
        self.button(frame,"Zapisz i sprawdź ponownie|Зберегти й перевірити знову", self.save, True)
        panes.setSizes([208,550,570])
        self.translate()
        self.clear()

    def t(self, key):
        return label(key, self.language)

    def title(self, key):
        obj = W.QLabel()
        self.texts.append((obj,key))
        return obj

    def button(self, layout, key, fn, primary=False):
        btn = W.QPushButton()
        btn.setProperty("primary",primary)
        self.texts.append((btn,key))
        btn.clicked.connect(lambda:fn())
        layout.addWidget(btn)
        return btn

    def combo(self, keys):
        obj = W.QComboBox()
        for key in keys:
            obj.addItem("",key)
        self.combos.append(obj)
        return obj

    def line(self, layout):
        box = W.QHBoxLayout()
        layout.addLayout(box)
        return box

    def translate(self):
        self.reason.setPlaceholderText(self.t("Powód / komentarz|Причина або коментар"))
        for field in self.edits.values():
            if isinstance(field,choices.Select):
                field.translate()
        for obj,key in self.texts:
            obj.setText(self.t(key))
        for obj in self.combos:
            for j in range(obj.count()):
                obj.setItemText(j,self.t(obj.itemData(j)))
        for j,(key,table) in enumerate(self.tables.items()):
            self.tabs.setTabText(j,self.t(key))
            hint = {"items":"Pozycje służą do wyboru konta|Позиції для вибору рахунку",
                    "vatGroups":"Jedna suma na stawkę z faktury|Один підсумок на ставку з фактури",
                    "split":"Opcjonalnie. Razem pełne netto|Необов’язково. Разом повне netto"}
            self.tabs.setTabToolTip(j,self.t(hint[key]))
            table.setHorizontalHeaderLabels([self.t(k) for k in TABLES[key]])
        self.tabs.setTabText(len(TABLES),self.t("Kraje i VAT|Країни й ПДВ"))
        self.tabs.setTabText(len(TABLES)+1,self.t("Strony i płatność|Сторони й оплата"))
        self.summary()
        if self.session:
            self._update_foreign_button()
        for j,i in enumerate(getattr(self,"visible",[])):
            self.queue.item(j).setText(self.caption(i))
        if self.index is not None:
            self.explain()

    def toggle(self):
        self.language = "UA" if self.language == "PL" else "PL"
        self.translate()
        preferences.config().setValue("language",self.language)

    def settings(self):
        self.stash()
        if self.pending:
            return self.warn("Zapisz zmiany|Збережіть зміни")
        before = self.root
        if preferences.setup(self) and self.cloud and before!=self.root:
            self.clear()
            self.restore_history(self.cloud[1])
            self.workspace()

    def restore_history(self,firm):
        try:
            self.history_keys,self.history_date = storage.csv_history(self.root,firm)
        except (OSError,ValueError,KeyError):
            self.history_keys,self.history_date = set(),""
            self.warn("Nie udało się odczytać rejestru CSV. Sprawdź folder roboczy.|Не вдалося прочитати реєстр CSV. Перевірте робочу папку.")

    def summary(self):
        self.account.setText(self.cloud[0].email if self.cloud else "")
        self.sign_out.setVisible(bool(self.cloud))
        self.firm_button.setVisible(bool(self.cloud or self.session))
        self.folder_button.hide()
        ready=len(getattr(self.session,"ready",{}))
        self.export_batch.setVisible(bool(ready and self.cloud and self.cloud[0].profile.get("export")))
        self.export_batch.setText(self.t("Eksport TXT|Експорт TXT")+f" ({ready})")
        self.report_button.setVisible(bool(self.session))
        self.files_button.hide()
        self.panes.setVisible(bool(self.session))
        self.welcome.setVisible(not self.session)
        self.start_cloud.setVisible(not self.cloud)
        self.start_queue.setVisible(bool(self.cloud))
        if self.cloud:
            for btn in self.cloud_buttons[:-1]:
                btn.setVisible(bool(self.session))
        self.guide.setText(self.t("Wybierz faktury na liście firmy. PDF pozostają w folderze roboczym.|Виберіть фактури у списку фірми. PDF зберігаються в робочій папці." if self.cloud else "Zaloguj się, wybierz firmę i dodaj PDF. Sprawdź dane i zatwierdź dokumenty przed utworzeniem plików dla Symfonii.|Увійдіть, виберіть фірму й додайте PDF. Звірте дані та затвердьте документи перед створенням файлів для Symfonia."))
        text = ""
        if self.session:
            text += f"    ·    {len(self.visible)} / {len(self.session.rows)}    ·    {self.session.work.name}"
            self.banner.setToolTip(str(self.session.work))
        else:
            self.banner.setToolTip("")
        if self.cloud:
            text="Supabase · "+self.cloud[1]["name"]+" · "+self.t("Automatyczna synchronizacja pól · PDF lokalnie|Автосинхронізація полів · PDF локально")+text
        self.banner.setText(text or str(self.root or "InvoiceImport"))

    def stash(self):
        if self.index is not None and self.baseline is not None:
            current = self.values(), self.reason.text(), self.check.isChecked()
            if current != self.baseline:
                self.pending[self.index] = current
            else:
                self.pending.pop(self.index, None)

    def change_scope(self):
        if self.session:
            self.stash()
            if self.pending and W.QMessageBox.question(
                    self,"InvoiceImport",self.t("Porzucić niezapisane zmiany?|Відкинути незбережені зміни?"),
                    W.QMessageBox.Yes|W.QMessageBox.No,W.QMessageBox.No)!=W.QMessageBox.Yes:
                for edit, value in zip(self.inputs,(self.session.actor,self.session.owner,self.session.year)):
                    edit.blockSignals(True)
                    edit.setText(value)
                    edit.blockSignals(False)
                return
        self.clear()

    def clear(self):
        self.index = None
        self.pending.clear()
        self.session = None
        self.show_foreign = False
        self.foreign_button.hide()
        self.stats_button.hide()
        self.refresh()

    def _is_foreign(self, i):
        r = self.session.rows[i]
        if "foreign_firm" in r.get("source", ()):
            return True
        if self.session.scope.get("selected") and self.session.matches.get(i) == "foreign_firm":
            return True
        return storage.foreign(r["fields"], self.session.owner)

    def _update_foreign_button(self):
        foreign_count = sum(1 for i in range(len(self.session.rows)) if self._is_foreign(i))
        if foreign_count:
            key = "Ukryj inne firmy|Сховати інші фірми" if self.show_foreign else "Pokaż inne firmy|Показати інші фірми"
            self.foreign_button.setText(f"{self.t(key)} ({foreign_count})")
            self.foreign_button.show()
        else:
            self.foreign_button.hide()

    def toggle_foreign(self):
        self.show_foreign = not self.show_foreign
        self.refresh()

    def refresh(self):
        self.queue.clear()
        self.select(-1)
        self.visible = []
        if self.session:
            self._update_foreign_button()
            for i,r in enumerate(self.session.rows):
                foreign = self._is_foreign(i)
                if not self.show_foreign and foreign:
                    continue
                if self.kind_filter.currentIndex() and self.kind_filter.currentData()!=r["fields"].get("kind","other"):
                    continue
                if self.route_filter.currentIndex() and self.route_filter.currentData()!=r["direction"]:
                    continue
                if self.filter.currentData()=="anomalies":
                    if not (foreign or storage.needs_review(self.session,i)):
                        continue
                if self.filter.currentIndex()==1 or self.filter.currentData() in (r["status"],"anomalies"):
                    self.visible.append(i)
                    self.queue.addItem(self.caption(i))
            self.queue.setCurrentRow(0)
        else:
            self.foreign_button.hide()
        self.summary()

    def caption(self,i):
        r = self.session.rows[i]
        if self.session.scope.get("selected"):
            state = self.session.matches[i]
            # Name the real problem, not only that the document is already stored.
            reason = storage.alert_reason(self.session,i)
            if reason and state in ("registered","file_created"):
                from .labels import LABELS
                state = reason if reason in LABELS else "review"
            return f"{r['fields'].get('number') or r['name']}\n{self.t(state)}  ·  {','.join(map(str,r['pages']))}"
        return f"{r['fields'].get('number') or r['name']}\n{self.t(r['status'])}  ·  {','.join(map(str,r['pages']))}"

    def explain(self):
        r = self.session.rows[self.index]
        entries = [self.t(k) for k in r["issues"]]
        from .booking_ui import entries as posting_lines
        if r["postings"]:
            entries.append(posting_lines(self.t,r["postings"]))
        if self.index in self.pending:
            entries.insert(0,self.t("Niezapisane zmiany|Незбережені зміни"))
        if self.session.reference:
            entries = [self.t(k) for k in r["issues"] if k not in r["source"] and k!="illustration"]
            if "foreign_firm" in r["source"]:
                entries = [self.t("Zmień firmę i ponownie otwórz PDF|Змініть фірму й відкрийте PDF знову")]
            elif r["source"] and not r["checked"]:
                entries.append(self.t("Sprawdź OCR|Звірте OCR"))
        if self.cloud:
            sync = r.get("sync") or {}
            if sync.get("dirty"):
                entries.insert(0,self.t("Zmiany tylko lokalnie|Правки лише локально"))
            elif sync.get("revision"):
                entries.insert(0,"Supabase  v"+str(sync["revision"]))
            if r["checked"] and not r["decision"] and r["fields"].get("kind") in ("invoice","advance"):
                entries.insert(0,self.t("Sprawdź konta księgowe na liście faktur|Перевірте рахунки обліку у списку фактур"))
        if r["fields"].get("kind")=="proforma":
            entries = [self.t("Pro forma · poza eksportem do Symfonii|Проформа · не експортується в Symfonia")]+[self.t(k) for k in r["issues"]]
        if r.get("direction"):
            entries.insert(0,self.t(r["direction"]))
        if r.get("output"):
            entries.append(self.t("Strony|Сторінки")+" "+str(r["pages"][0])+"–"+str(r["pages"][-1]))
        if not self.session.scope.get("selected") and "foreign_firm" in r["source"]:
            entries.insert(0,self.t("foreign_firm"))
        if self.session.scope.get("selected"):
            state = self.session.matches[self.index]
            entries.insert(0,self.t(state))
            if state in ("registered","file_created","duplicate_candidate","version_conflict","symfonia_match","foreign_firm"):
                self.recognize_button.setEnabled(False)
        if self.index in getattr(self.session,"booking_errors",{}):
            from .labels import LABELS
            reason=self.session.booking_errors[self.index]
            entries=[self.t("Lista faktur → Kontrahent i konta księgowe|Список фактур → Контрагент і рахунки обліку")]
            if reason in LABELS:
                entries.append(self.t(reason))
        for fix in r["fields"].get("autoFix",[]):
            if fix["field"]=="items":
                entries.append(self.t("Usunięto podpozycje|Прибрано підрядки")+f": {fix['before']} → {fix['after']}")
                continue
            entries.append(self.t("Poprawiono ilość, pozycja|Виправлено кількість, позиція")+f" {fix['line']}: {fix['before']} → {fix['after']}")
        if self.session.scope.get("selected") and self.session.matches[self.index]=="version_conflict":
            f = r["fields"]
            key = quick.identity(f)
            for x in self.session.register:
                if quick.identity(dict(seller=x["seller_nip"],issue=x["issued"],number=x["number"]))==key:
                    entries.append(self.t("W bazie|У базі")+f": {x['issued']}, {x.get('gross') or '—'} · PDF: {f.get('issue')}, {f.get('gross')} · "
                                   +self.t("porównaj z oryginałem i pobierz dane z bazy|звірте з оригіналом і завантажте дані з бази"))
        uncertain = r["fields"].get("ocrReview",[])
        for k,edit in self.edits.items():
            edit.setStyleSheet("background:#ffedc4;color:#754200" if k in uncertain else "")
            hits = r["fields"].get("ocrEvidence",{}).get(k,[])
            edit.setToolTip("OCR   "+", ".join(str(h["value"]) for h in hits))
        if uncertain:
            entries.append(self.t("Sprawdź z oryginałem|Звірте з оригіналом")+" · "+", ".join(self.t(k) for k in dict.fromkeys(uncertain)))
        self.alert.setText(r["name"]+"\n"+" · ".join(entries))
        self.example.setVisible(bool(r["illustration"]))
        if r["illustration"]:
            text = self.t("Proponowane konta · netto|Запропоновані рахунки · без ПДВ")+" · "+self.session.reference[0]["year"]
            for p in r["illustration"]:
                text += "\n"+posting_lines(self.t,[p])+"   ·   "+p["name"]
            self.example.setText(text)

    def select(self,j):
        self.stash()
        self.index = None
        self.preview.clear()
        self.preview.resize(1,1)
        self.counter.clear()
        self.alert.clear()
        self.example.clear()
        self.example.hide()
        self.reason.clear()
        self.check.setChecked(False)
        self.kind.setCurrentIndex(-1)
        for edit in self.edits.values():
            edit.clear()
        for table in self.tables.values():
            table.setRowCount(0)
        self.editor.setEnabled(j>=0)
        if j<0:
            return
        self.index = self.visible[j]
        r = self.session.rows[self.index]
        f = r["fields"]
        self.recognize_button.setEnabled(f.get("kind")!="proforma" and "foreign_firm" not in self.session.rows[self.index]["source"])
        kind = self.kind.findData(f.get("kind","other"))
        self.kind.setCurrentIndex(kind if kind >= 0 else self.kind.findData("other"))
        for key,edit in self.edits.items():
            edit.setText(f.get(key,""))
        doc = self.session.document(r)
        for key,table in self.tables.items():
            rows = f.get(key,doc.get(key,[]))
            table.blockSignals(True)
            table.setRowCount(len(rows))
            for n,row in enumerate(rows):
                for k,field in enumerate(TABLES[key]):
                    table.setItem(n,k,W.QTableWidgetItem(str(row.get(field,""))))
            table.blockSignals(False)
            table.resizeRowsToContents()
        self.check.setChecked(r["checked"])
        self.reason.setText(r["reason"])
        self.baseline = self.values(), self.reason.text(), self.check.isChecked()
        if self.index in self.pending:
            saved, reason, checked = self.pending[self.index]
            self.kind.setCurrentIndex(self.kind.findData(saved["kind"]))
            for key, edit in self.edits.items():
                edit.setText(saved.get(key,""))
            for key, table in self.tables.items():
                table.blockSignals(True)
                table.setRowCount(len(saved[key]))
                for n, row in enumerate(saved[key]):
                    for k, field in enumerate(TABLES[key]):
                        table.setItem(n,k,W.QTableWidgetItem(row[field]))
                table.blockSignals(False)
            self.reason.setText(reason)
            self.check.setChecked(checked)
        self.explain()
        self.page, self.zoom = 0,1
        self.draw()

    def draw(self,step=0,scale=1):
        if self.index is None:
            return
        self.preview.clear()
        try:
            with pdf.open(stream=self.session.data(self.index),filetype="pdf") as src:
                self.page = max(0,min(self.page+step,len(src)-1))
                self.counter.setText(f"{self.page+1} / {len(src)}")
                self.zoom = max(.5,min(4,self.zoom*scale))
                page = src[self.page]
                factor = min(3000/max(page.rect.width,page.rect.height),
                             max(400,self.scroll.viewport().width()-24)*self.zoom/page.rect.width)
                pix = QPixmap()
                pix.loadFromData(page.get_pixmap(matrix=pdf.Matrix(factor,factor)).tobytes("png"))
                self.preview.setPixmap(pix)
                self.preview.resize(pix.size())
                self.scroll.verticalScrollBar().setValue(0)
        except (ValueError,TypeError,RuntimeError,OSError):
            self.alert.setText(self.t("no_pdf"))
            self.editor.setEnabled(False)

    def add_row(self):
        table=self.tabs.currentWidget()
        if not isinstance(table,W.QTableWidget):
            return
        table.insertRow(table.rowCount())

    def remove_row(self):
        table=self.tabs.currentWidget()
        if not isinstance(table,W.QTableWidget):
            return
        if table.currentRow()>=0:
            table.removeRow(table.currentRow())

    def values(self):
        fields = {k:v for k,v in self.session.rows[self.index]["fields"].items() if k in ("ocrReview","ocrEvidence")}
        fields.update({k:e.text().strip() for k,e in self.edits.items()})
        if not any(fields[k] for k in gemini.TRADE) and not any(
                k in self.session.rows[self.index]["fields"] for k in gemini.TRADE):
            for k in gemini.TRADE:
                fields.pop(k)
        fields["kind"] = self.kind.currentData()
        for key,t in self.tables.items():
            fields[key] = [{k:(t.item(i,j).text().strip() if t.item(i,j) else "")
                            for j,k in enumerate(TABLES[key])} for i in range(t.rowCount())]
        for key in ("net","vat","gross"):
            fields[key] = gemini.normalize_number(fields[key], fields.get("currency"))
        for table in TABLES:
            for row in fields[table]:
                for key in ("net","vat","gross","quantity","unitPrice","amount"):
                    if key in row:
                        row[key] = gemini.normalize_number(row[key], fields.get("currency") if key != "quantity" else None)
        return fields

    def save(self,action="edit"):
        if self.index is None:
            return
        if "foreign_firm" in self.session.rows[self.index]["source"] or storage.foreign(self.values(),self.session.owner):
            f = self.values()
            firm_label = f"{self.cloud[1]['name']} ({self.session.owner})" if self.cloud else self.session.owner
            msg = (f"{self.t('foreign_firm')}\n"
                   f"{self.t('Wybrana firma|Вибрана фірма')}: {firm_label}\n"
                   f"{self.t('seller')}: {f.get('seller') or '—'}\n"
                   f"{self.t('buyer')}: {f.get('buyer') or '—'}")
            return W.QMessageBox.warning(self,"InvoiceImport",msg)
        from .quick import identity
        if self.values().get("ksef"):
            import re
            if not re.fullmatch(r"[A-Z0-9]{10}-[0-9]{8}-[A-Z0-9]{12}-[A-Z0-9]{2}",self.values()["ksef"].upper()):
                return self.warn("Sprawdź numer KSeF|Звірте номер KSeF")
        if self.history_keys and identity(self.values()) in self.history_keys:
            return self.warn("symfonia_match")
        selected = self.session.scope.get("selected")
        if selected and self.session.matches[self.index] in ("registered","file_created"):
            return self.warn("Otwórz istniejącą fakturę na liście firmy.|Відкрийте наявну фактуру у списку фірми.")
        try:
            self.session.data(self.index)
            changed=action=="edit" and self.session.rows[self.index]["fields"]!=self.values()
            self.session.update(self.index,self.values(),action,self.reason.text(),self.check.isChecked(),
                                firm=self.cloud[1]["id"] if self.cloud and self.kind.currentData()!="proforma" else None)
            self.session.matches=quick.match_rows(self.session,self.session.register)
            storage.organize(self.session,self.index)
            current = self.index
            if hasattr(self.session,"remote") and (changed or action=="duplicate"):
                quick.record(self.session,current,"edit" if changed else "duplicate")
            self.pending.pop(current,None)
            self.index = None
            self.refresh()
            if current in self.visible:
                self.queue.setCurrentRow(self.visible.index(current))
            if selected and self.session.rows[current]["fields"].get("issue","")[:4]!=self.session.year:
                self.banner.setText(self.t("Tylko lokalnie. Sprawdź datę i rok firmy.|Лише локально. Перевірте дату та рік фірми."))
            elif selected and (not self.session.rows[current]["checked"] or action!="edit"):
                from .sync import local_reason
                reason = self.t(local_reason(self.session, self.cloud[1], current)) if self.cloud else self.t("not_checked")
                self.banner.setText(f"{self.t('local_only')}: {reason}")
            elif self.cloud and self.session.rows[current]["fields"].get("kind")!="proforma":
                self.auto_sync(current)
        except (ValueError,OSError,TypeError):
            self.warn("Sprawdź PDF i powód decyzji|Перевірте PDF і причину рішення")

    def warn(self,key):
        W.QMessageBox.warning(self,"InvoiceImport",self.t(key))

    def help(self):
        W.QMessageBox.information(self,"InvoiceImport",self.t(
            "Wybierz firmę, dodaj PDF spoza folderu roboczego i sprawdź podział stron. "
            "Na liście faktur wybierz Otwórz PDF lub Edytuj fakturę. Pro forma trafia do osobnego folderu Proformy. "
            "Sprawdź strony, podsumowanie faktury i VAT. Kwoty z kropką lub przecinkiem, stawki bez %. "
            "Zapisz przed zmianą dokumentu. Gemini otrzymuje wybrany dokument po potwierdzeniu lub automatycznie według ustawień administratora. "
            "Raport obejmuje również pominięte dokumenty.|"
            "Виберіть фірму, додайте PDF поза робочою папкою й перевірте поділ сторінок. "
            "У списку фактур виберіть «Відкрити PDF» чи «Редагувати фактуру». Проформи зберігаються в папці Proformy. "
            "Звірте сторінки, підсумок фактури та VAT. Суми вводьте з крапкою або комою, ставки без %. "
            "Збережіть зміни перед переходом. Gemini отримує вибраний документ після підтвердження або автоматично за налаштуванням адміністратора. "
            "Звіт охоплює також пропущені документи."))

    def run(self,fn,done):
        self.centralWidget().setEnabled(False)
        self.banner.setText(self.t("Przetwarzanie…|Обробка…"))
        self.worker = Task(fn)
        def finish():
            result = self.worker.result
            self.worker.deleteLater()
            self.worker = None
            self.centralWidget().setEnabled(True)
            self.summary()
            if isinstance(result,Exception):
                if self.cloud and isinstance(result,OSError):
                    self.warn("Sprawdź pliki i połączenie. Zapis lokalny można ponowić w bazie.|Перевірте файли й з’єднання. Локальний запис можна повторити в базі.")
                elif str(result)=="pagination":
                    self.warn("Gemini nie potwierdził podziału stron. Sprawdź PDF lub wybierz mniejszy plik.|Gemini не підтвердив межі документів. Перевірте PDF або виберіть менший файл.")
                elif str(result) in ("role","size","model","limit","uncertain","request"):
                    self.warn(self.gemini_status(str(result)))
                elif str(result)=="stale":
                    self.warn("Sprawdź wersje i duplikaty na liście faktur przed eksportem.|Перед експортом звірте версії та дублі у списку фактур.")
                elif str(result) in ("busy","managed","missing_key","budget_or_count_limit"):
                    self.warn(str(result))
                elif str(result).startswith("HTTP "):
                    self.warn(self.gemini_status(str(result)))
                elif str(result)=="missing":
                    self.warn("Brak wersji w bazie|У базі немає версії")
                elif str(result) in ("separate input and output","use empty output directory","input changed"):
                    self.warn("Wybierz osobny, pusty folder roboczy dla tego zestawu PDF.|Для цього набору PDF виберіть окрему порожню робочу папку.")
                elif str(result)=="selection":
                    self.warn("Wybierz PDF z jednego folderu, do 32 MB każdy.|Виберіть PDF з однієї папки, кожен до 32 МБ.")
                else:
                    self.warn("Sprawdź dane, folder i limity|Перевірте дані, папку й ліміти")
            else:
                done(result)
        self.worker.finished.connect(finish)
        self.worker.start()

    def closeEvent(self,event):
        self.stash()
        if self.worker or (self.queue_page and self.queue_page.worker) or (self.pending and self.isVisible() and W.QMessageBox.question(
                self,"InvoiceImport",self.t("Porzucić niezapisane zmiany?|Відкинути незбережені зміни?"),
                W.QMessageBox.Yes|W.QMessageBox.No,W.QMessageBox.No)!=W.QMessageBox.Yes):
            event.ignore()
        else:
            super().closeEvent(event)

    def logout(self):
        self.stash()
        if self.pending:
            return self.warn("Zapisz zmiany|Збережіть зміни")
        self.disconnect_cloud()
        for field in self.inputs:
            field.clear()

    def disconnect_cloud(self):
        self.history_keys = set()
        self.history_date=self.folder=""
        self.baseline=None
        if self.cloud:
            self.cloud[0].logout()
        self.cloud=None

        for button in self.cloud_buttons:
            button.hide()
        for field in self.inputs:
            field.setReadOnly(False)
        self.clear()

    def companies(self):
        from .company_ui import Companies
        self.stash()
        if self.pending:
            return self.warn("Zapisz zmiany|Збережіть зміни")
        dialog=Companies(self)
        dialog.exec()
        company=dialog.selected
        if company:
            self.disconnect_cloud()
            self.cloud=(dialog.client,company)
            self.restore_history(company)
            self.files_button.hide()
            for field,value in zip(self.inputs,(dialog.email.text().strip(),company["nip"],str(company["year"]))):
                field.setText(value)
                field.setReadOnly(True)
            for button in self.cloud_buttons:
                button.show()
            self.summary()
            self.workspace()
        else:
            dialog.client.logout()
        dialog.deleteLater()

    def sync_invoice(self,send):
        if not self.cloud or self.index is None:
            return
        self.stash()
        i=self.index
        if i in self.pending:
            return self.warn("Zapisz zmiany|Збережіть зміни")
        client,company=self.cloud
        row=self.session.rows[i]
        if "foreign_firm" in row["source"]:
            return self.warn("foreign_firm")
        digest=row["digest"]
        if row["fields"].get("kind")=="proforma":
            return self.warn("Pro forma · tylko lokalnie|Проформа · лише локально")
        if not digest:
            return self.warn("no_pdf")
        action=self.t("Zapisać pola w Supabase?|Зберегти поля в Supabase?") if send else self.t(
            "Zastąpić lokalne pola wersją z Supabase?|Замінити локальні поля версією з Supabase?")
        if W.QMessageBox.question(self,"InvoiceImport",company["name"]+" · "+row["name"]+"\n"+action,
                W.QMessageBox.Yes|W.QMessageBox.No,W.QMessageBox.No)!=W.QMessageBox.Yes:
            return
        self.auto_sync(i,discard=not send)

    @property
    def revisions(self):
        return {r["digest"]:r["sync"]["revision"] for r in self.session.rows if r.get("sync")} if self.session else {}

    def export_recognized(self):
        self.stash()
        if self.pending:
            return self.warn("Zapisz zmiany|Збережіть зміни")
        if not self.session or not getattr(self.session,"ready",{}):
            return
        def done(path):
            self.refresh()
            self.banner.setText(self.t("Zapisano TXT|TXT збережено")+" · "+str(path))
        self.run(lambda:quick.export_ready(self.session,self.root),done)

    def auto_sync(self,only=None,discard=False,approve=False):
        from .sync import synchronize, local_reason
        client,company = self.cloud
        current = self.index
        def done(counts):
            if self.session.scope.get("selected"):
                for i,row in enumerate(self.session.rows):
                    if row.get("sync",{}).get("revision") and not row["sync"]["dirty"]:
                        self.session.matches[i]="registered"
            self.index = None
            self.refresh()
            if current in self.visible:
                self.queue.setCurrentRow(self.visible.index(current))
            labels = ("Zapisano|Записано","Pobrano|Отримано","Konflikty|Конфлікти","Lokalnie|Локально")
            text = company["name"]+"     ·     "+"     ·     ".join(
                f"{self.t(label)}   {value}" for label,value in zip(labels,counts.values()))
            if approve:
                self.filter.setCurrentIndex(self.filter.findData("anomalies"))
                text+=" · "+self.t("Gotowe do TXT|Готові до TXT")+f" {len(getattr(self.session,'ready',{}))}"
            if counts["local"]:
                targets = [only] if only is not None else range(len(self.session.rows))
                reasons = sorted({self.t(local_reason(self.session, company, i)) for i in targets})
                if reasons:
                    text += "     ·     " + ", ".join(reasons)
            self.banner.setText(text)
            if counts["conflict"]:
                self.warn("W bazie jest inna wersja tej faktury. Porównaj dane i użyj „Pobierz z bazy”.|У базі інша версія цієї фактури. Порівняйте дані й натисніть «Завантажити з бази».")
        def sync_now():
            counts=synchronize(self.session,client,company,only=only,discard=discard)
            if approve and counts["saved"]:
                quick.approve_saved(self.session,[only])
            storage.save_alerts(self.session)
            return counts
        self.run(sync_now,done)

    def workspace(self,demo=False):
        from .queue_ui import Queue
        from .demo import Demo
        self.stash()
        if self.pending:
            return self.warn("Zapisz zmiany|Збережіть зміни")
        if demo:
            if not hasattr(self,"sandbox"):
                self.sandbox = Demo()
            client,company = self.sandbox,self.sandbox.firm
        else:
            client,company = self.cloud
        dialog = Queue(self,client,company,demo)
        if demo:
            dialog.exec()
            dialog.deleteLater()
            return
        self.queue_page = dialog
        dialog.setWindowFlags(Qt.Widget)
        self.stack.addWidget(dialog)
        self.stack.setCurrentWidget(dialog)
        def back(_):
            self.stack.setCurrentIndex(0)
            self.stack.removeWidget(dialog)
            self.queue_page = None
            dialog.deleteLater()
            if getattr(dialog,"signing_out",False):
                self.logout()
            elif getattr(dialog,"switch_to",None):
                self.clear()
                target = dialog.switch_to
                self.cloud=client,target
                self.restore_history(target)
                self.owner.setText(target["nip"])
                self.year.setText(str(target["year"]))
                self.workspace()
            elif getattr(dialog,"resume",None):
                self.check_pdfs([],resume=dialog.resume)
            elif dialog.selected_pdfs:
                self.check_pdfs(dialog.selected_pdfs)
            elif self.session:
                self.auto_sync()
        dialog.finished.connect(back)

    def gemini_status(self,status):
        if status.startswith("HTTP "):
            return status+" · "+self.t("Sprawdź klucz i limit API. Dla 429 lub 5xx spróbuj później.|Перевірте ключ і ліміти API. Для 429 або 5xx повторіть пізніше.")
        return self.t(status)

    def other_company(self,session):
        client,active = self.cloud
        for i,row in enumerate(session.rows):
            if session.matches[i]!="foreign_firm":
                continue
            fields = row["fields"]
            sides = {fields.get(k):fields.get(k+"Name") for k in ("seller","buyer")}
            firms = [c for c in getattr(client,"firms",[]) if c["nip"] in sides and c["id"]!=active["id"]]
            for c in firms:
                sides[c["nip"]]=c["name"]
            info = "Inna firma / Інша фірма  ·  Inne firmy\n"+row["name"]+"\n"
            info += "\n".join(f"{name or '—'}  ·  NIP {tax or '—'}" for tax,name in sides.items())
            self.banner.setText(info)
            if not firms or not row["output"]:
                continue
            for c in firms:
                msg = info+"\n\n"+self.t("Przejść do firmy i otworzyć ten PDF?|Перейти до фірми й відкрити цей PDF?")+"\n"+c["name"]
                if W.QMessageBox.question(self,"InvoiceImport",msg,W.QMessageBox.Yes|W.QMessageBox.No,W.QMessageBox.No)==W.QMessageBox.Yes:
                    source=session.work/row["output"]
                    self.clear()
                    self.cloud=client,c
                    self.restore_history(c)
                    self.owner.setText(c["nip"])
                    self.year.setText(str(c["year"]))
                    self.check_pdfs([source],internal=True)
                    return True
        return False

    def batch_notice(self,session):
        reasons=[storage.alert_reason(session,i) for i in range(len(session.rows))]
        duplicate=sum(k in storage.DUPLICATES for k in reasons)
        foreign=reasons.count("foreign_firm")
        other=sum(bool(k) for k in reasons)-duplicate-foreign
        parts=[self.t("Gotowe do TXT|Готові до TXT")+f": {len(getattr(session,'ready',{}))}"]
        for n,title in [(duplicate,"Duplikaty lub już zapisane|Дублі або вже збережені"),
                        (foreign,"Inne firmy|Інші фірми"),(other,"Do sprawdzenia|До перевірки")]:
            if n:
                parts.append(self.t(title)+f": {n}")
        if duplicate+foreign+other:
            parts.append(self.t("Lista faktur → Pominięte PDF|Список фактур → Пропущені PDF"))
        return "   ·   ".join(parts)

    def check_pdfs(self,paths,starts=None,resume=None,internal=False):
        client,company = self.cloud
        actor = self.actor.text()
        if self.session and resume==self.session.work.parent:
            return
        cfg=client.profile
        allowed=bool(cfg.get("ai") and cfg.get("configured"))
        ask_first=not resume or not (resume/"Podział"/"batch.json").exists()
        if allowed and not cfg.get("automatic") and ask_first:
            message=self.prompt()+"\n"+self.t("Podział i odczyt PDF|Поділ і розпізнавання PDF")+f" · {len(paths)}"
            if W.QMessageBox.question(self,"Gemini",message,W.QMessageBox.Yes|W.QMessageBox.No,W.QMessageBox.No)!=W.QMessageBox.Yes:
                return
        def loaded(session):
            self.clear()
            self.session = session
            self.show_foreign = False
            self.folder = str(session.work.parent/"Oryginały")
            self.filter.setCurrentIndex(self.filter.findData("anomalies"))
            self.kind_filter.setCurrentIndex(0)
            self.route_filter.setCurrentIndex(0)
            self.refresh()
            foreign_count = sum(1 for i in range(len(session.rows)) if self._is_foreign(i))
            note = self.t("Porównano z Supabase. Historia FK tylko w zakresie CSV.|Звірено із Supabase. Історія FK лише в межах CSV.")
            if foreign_count:
                note += f"   ·   {self.t('skipped_foreign')}: {foreign_count}"
            self.banner.setText(note)
            indices = [i for i,state in session.matches.items() if state in ("draft","review")
                       and not session.rows[i]["checked"] and not session.rows[i]["decision"]
                       and not session.rows[i]["fields"].get("vatGroups")
                       and session.rows[i]["fields"].get("kind")!="statement"
                       and not set(session.rows[i]["source"]).intersection(("multiple_documents","pagination","conflict_number","unsupported_kind","conflict_seller","conflict_buyer","conflict_issue"))]
            pending_push = [
                i for i, r in enumerate(session.rows)
                if r.get("checked") and not r.get("decision") and r["fields"].get("vatGroups")
                and session.matches.get(i) not in ("registered", "file_created", "symfonia_match", "foreign_firm", "proforma", "outside_year", "duplicate_candidate", "local_match")
                and not (r.get("sync") or {}).get("revision")
            ]
            if pending_push and not indices:
                def push_ready():
                    from .sync import synchronize
                    confirmed = []
                    conflicts = []
                    for idx in pending_push:
                        r = session.rows[idx]
                        if (r.get("sync") or {}).get("firm") != company["id"]:
                            rows = session.rows.copy()
                            rows[idx] = dict(r, sync=dict(firm=company["id"], revision=0, dirty=True))
                            session.persist(rows, session.events)
                        res = synchronize(session, client, company, only=idx)
                        if res["saved"]: confirmed.append(idx)
                        if res["conflict"]:
                            conflicts.append(idx)
                    session.matches = quick.match_rows(session, session.register)
                    session.matches.update(dict.fromkeys(conflicts,"version_conflict"))
                    for i, r in enumerate(session.rows):
                        if (r.get("sync") or {}).get("revision") and not r["sync"]["dirty"]:
                            session.matches[i] = "registered"
                    quick.approve_saved(session,confirmed)
                    storage.save_alerts(session)
                    return len(confirmed)
                def pushed(res):
                    self.index = None
                    self.refresh()
                    self.banner.setText(self.batch_notice(session))
                self.run(push_ready, pushed)
                return
            if not indices:
                self.banner.setText(self.batch_notice(session))
                return
            cfg=client.profile
            if not cfg["ai"] or not cfg["configured"]:
                self.banner.setText(self.t("role" if not cfg["ai"] else "missing_key")+" · Gemini")
                return
            if cfg["automatic"]:
                self.banner.setText(self.balance()+"   ·   Gemini")
            message=self.prompt()+"\n"+"\n".join(f'{session.rows[i]["name"]}   ·   {session.rows[i]["pages"]}' for i in indices[:10])
            if not ask_first and not cfg["automatic"] and W.QMessageBox.question(self,"Gemini",message,W.QMessageBox.Yes|W.QMessageBox.No,W.QMessageBox.No)!=W.QMessageBox.Yes:
                return
            def done(result):
                self.index = None
                count,status = result
                self.filter.setCurrentIndex(self.filter.findData("anomalies"))
                self.refresh()
                note=self.batch_notice(session)
                if status!="ok":
                    note+=f"   ·   {count}/{len(indices)}   "+self.gemini_status(status)
                self.banner.setText(note)
            self.run(lambda:quick.recognize(session,indices,self.progress.emit,auto_sync=True),done)
        self.run(lambda:quick.prepare(paths,client,company,actor,starts=starts,history=self.history_keys,
            root=self.root,resume=resume,internal=internal,progress=self.progress.emit,segment_pdf=allowed),loaded)

    def open_folder(self):
        self.workspace()

    def resplit(self):
        if self.index is None:
            return
        name = self.session.rows[self.index]["name"]
        current = ",".join(str(r["pages"][0]) for r in self.session.rows if r["name"]==name and r["pages"])
        text,ok = W.QInputDialog.getText(self,name,self.t(
            "Pierwsze strony dokumentów (1,3,5). Nowy folder bez poprzednich zmian.|"
            "Перші сторінки документів (1,3,5). Нова папка без попередніх змін."),text=current)
        if ok:
            starts = dict(self.session.scope["starts"])
            try:
                starts[name] = [int(x) for x in text.split(",")]
            except ValueError:
                return self.warn("pagination")
            if self.session.scope.get("selected"):
                self.stash()
                if self.pending:
                    return self.warn("Zapisz zmiany|Збережіть зміни")
                return self.check_pdfs([Path(self.folder)/p for p in self.session.scope["sources"]],starts,internal=True)


    def balance(self):
        from .management import balance
        return balance(self.t,self.cloud[0].profile["budget"])

    def prompt(self):
        return self.balance()+"\n"+self.t("Wysłać PDF do płatnego Gemini? Przy rozbieżnościach do 4 dodatkowych odczytów wycinków na fakturę. Limit ponowień|Надіслати PDF платному Gemini? За розбіжностей до 4 додаткових читань фрагментів на фактуру. Ліміт повторів")+f" · {self.cloud[0].profile['retries']}"

    def recognize(self):
        if self.index is None:
            return
        r = self.session.rows[self.index]
        if self.session.matches[self.index]=="foreign_firm" or storage.foreign(self.values(),self.session.owner):
            return self.warn("foreign_firm")
        if self.kind.currentData()=="proforma" or r["fields"].get("kind")=="proforma":
            return self.warn("Pro forma · bez rozpoznawania w Gemini|Для проформи розпізнавання в Gemini вимкнено")
        if not self.cloud:
            return self.warn("login")
        question = self.prompt()
        if W.QMessageBox.question(self,"Gemini",question+f"\n{r['name']} · {r['pages']}",
                                  W.QMessageBox.Yes|W.QMessageBox.No,W.QMessageBox.No)!=W.QMessageBox.Yes:
            return
        def done(result):
            if not result.get("fields"):
                return self.warn(self.gemini_status(result["status"])+"\n"+self.balance())
            merged = quick.merge(r,result)
            preview = quick._preview_matches(self.session, i, merged)
            accepted, anomalies = quick.can_auto_accept(
                self.session, i, merged, issue_check=result.get("issueCheck"), matches=preview
            )
            firm_id = self.cloud[1]["id"] if accepted else None
            self.session.update(i, merged, "recognize", checked=accepted, firm=firm_id)
            self.session.matches=quick.match_rows(self.session,self.session.register)
            storage.organize(self.session,i)
            storage.save_alerts(self.session)
            self.index=None
            self.pending.pop(i,None)
            self.refresh()
            if i in self.visible:
                self.queue.setCurrentRow(self.visible.index(i))
            if accepted:
                self.auto_sync(i,approve=True)
            else:
                details = ", ".join(self.t(k) for k in anomalies) if anomalies else self.t("not_checked")
                self.banner.setText(f"{self.t('anomalies')}: {details}   ·   {self.balance()}")
        i = self.index
        def request():
            result=self.session.recognize(i)
            if result.get("fields"):
                event=quick.metric(self.session,i,"recognized")
                event["kind"]=result["fields"].get("kind","other")
                self.cloud[0].events(self.cloud[1],[event])
            return result
        self.run(request,done)
        self.banner.setText("Gemini + OCR   ·   "+r["name"])

    def delivery(self):
        from .delivery_ui import DeliveryDialog
        if self.cloud:
            return self.workspace()
        if not self.session:
            return self.help()
        self.stash()
        if self.pending:
            return self.warn("Zapisz zmiany|Збережіть зміни")
        if self.session.reference:
            return self.warn("illustration")
        try:
            DeliveryDialog(self).exec()
        except (OSError,ValueError,TypeError,KeyError):
            self.warn("Sprawdź dokumenty i pliki do importu|Перевірте документи й файли для імпорту")

    def report(self):
        if not self.session:
            return self.help()
        self.stash()
        if self.pending:
            return self.warn("Zapisz zmiany|Збережіть зміни")
        try:
            path = self.session.report()
            W.QMessageBox.information(self,self.t("Raport|Звіт"),str(path))
        except (OSError,ValueError):
            self.warn("Sprawdź PDF i folder raportu|Перевірте PDF і папку звіту")

    def statistics(self):
        if self.session and self.db:
            try:
                registry.stats(self.db,self.session.actor,self.session.owner)
            except (PermissionError,sqlite3.Error):
                self.stats_button.hide()
                return self.warn("Brak dostępu|Немає доступу")
            count,cost = self.session.usage()
            lines = [f"Gemini   {count}   ${cost/1e6:.6f}"]
            for key in ("review","draft","defer","duplicate","exclude"):
                lines.append(f"{self.t(key)}   {sum(r['status']==key for r in self.session.rows)}")
            W.QMessageBox.information(self,self.t("Statystyki|Статистика"),"\n".join(lines))


def main():
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QIcon
    app = W.QApplication(sys.argv)
    app.setApplicationName("InvoiceImport")
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("invoice.ico"))))
    if "--self-check" in sys.argv:
        from .check11 import run
        return run(app)
    if "--demo" in sys.argv and not getattr(sys,"frozen",False):
        example=Window("PL")
        return example.workspace(True)
    settings = preferences.config()
    language = settings.value("language")
    if language not in ("PL","UA"):
        language,ok = W.QInputDialog.getItem(None,"InvoiceImport","Język / Мова",["PL","UA"],0,False)
        if not ok:
            return
    window = Window(language)
    if settings.value("root") and Path(settings.value("root")).is_dir():
        window.root = Path(settings.value("root"))
    elif not preferences.setup(window):
        return
    window.showMaximized()
    QTimer.singleShot(0,window.companies)
    app.exec()
    settings.setValue("language",window.language)


if __name__=="__main__":
    main()
