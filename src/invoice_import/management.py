"""Shared administration and analytics tabs. All authorization is enforced in Postgres."""
from PySide6 import QtWidgets as W
from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QColor, QPainter
from .booking_ui import button, line, item

USD=1_000_000


def balance(t,b):
    pct=int(b["percent"])
    warning=t("Uwaga|Увага")+" · " if pct>=80 else ""
    return (warning+t("Wykorzystano|Використано")+f" {pct}%   ·   "+
            t("Dostępne teraz|Доступно зараз")+f" ${b['remaining']/USD:.4f}   ·   "+
            t("Firma|Підприємство")+f" ${b['orgLeft']/USD:.2f} / ${b['orgLimit']/USD:.2f}")


def indicator(t,bar,b):
    bar.setRange(0,100)
    bar.setValue(int(b["percent"]))
    bar.setFormat(balance(t,b))
    bar.setAlignment(Qt.AlignCenter)
    bar.setMinimumHeight(32)
    color="#f4a8a8" if b["percent"]>=95 else "#ffda8a" if b["percent"]>=80 else "#a5d6fa"
    bar.setStyleSheet("QProgressBar{background:#edf4fc;color:#102f51;border:0;border-radius:5px;font-weight:600}"
                      "QProgressBar::chunk{background:"+color+";border-radius:5px}")


def spin(limit=100000,money=False):
    field=W.QDoubleSpinBox() if money else W.QSpinBox()
    field.setRange(0,limit)
    field.setButtonSymbols(W.QAbstractSpinBox.NoButtons)
    if money:
        field.setPrefix("$ ")
    return field


class Admin:
    def __init__(self,q,layout):
        self.q,self.client,self.t=q,q.client,q.t
        t=q.t
        self.bar=W.QProgressBar()
        layout.addWidget(self.bar)
        columns=line(layout)
        def panel(title):
            box=W.QGroupBox(t(title))
            columns.addWidget(box,1)
            form=W.QFormLayout(box)
            form.setContentsMargins(18,20,18,16)
            form.setSpacing(12)
            form.setFieldGrowthPolicy(W.QFormLayout.AllNonFixedFieldsGrow)
            return form
        people=panel("Konto pracownika|Обліковий запис")
        self.users=W.QComboBox()
        self.users.setMinimumContentsLength(16)
        self.users.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        people.addRow("Email",self.users)
        self.role=W.QComboBox()
        for role in ("assistant","accountant","manager","admin"):
            self.role.addItem(t(role),role)
        people.addRow(t("Rola|Роль"),self.role)
        self.flags={}
        for key,title in zip(("active","ai","approve","export"),("Aktywne|Активний","Gemini","Zatwierdzanie|Затвердження","Eksport i wynik importu|Експорт і результат імпорту")):
            self.flags[key]=W.QCheckBox(t(title))
            people.addRow(self.flags[key])
        self.firms=W.QListWidget()
        self.firms.setMinimumHeight(140)
        people.addRow(item(t("Firmy · administrator ma dostęp do wszystkich|Фірми · адміністратор має доступ до всіх")))
        people.addRow(self.firms)
        self.role.currentIndexChanged.connect(self.permissions)
        self.users.currentIndexChanged.connect(self.choose)
        limits=panel("Limity pracownika · Gemini|Ліміти працівника · Gemini")
        self.values={}
        for key,title in zip(("daily","monthly","documents","pages"),("USD / dzień|USD / день","USD / miesiąc|USD / місяць","Faktury / miesiąc|Фактури / місяць","Strony / miesiąc|Сторінки / місяць")):
            self.values[key]=spin(money=key in ("daily","monthly"))
            limits.addRow(t(title),self.values[key])
        note=item(t("0 blokuje użycie. Powtórzenie nie zwiększa liczby dokumentów ani stron. Asystent nie może zatwierdzać ani eksportować.|0 блокує використання. Повтори не збільшують кількість документів і сторінок. Асистент не може затверджувати й експортувати."))
        note.setWordWrap(True)
        limits.addRow(note)
        save=W.QPushButton(t("Zapisz konto i limity|Зберегти обліковий запис і ліміти"))
        save.setProperty("primary",True)
        save.clicked.connect(self.save_user)
        limits.addRow(save)
        settings=panel("Wspólny Gemini|Спільний Gemini")
        self.monthly=spin(money=True)
        settings.addRow(t("Firma · USD / miesiąc|Підприємство · USD / місяць"),self.monthly)
        self.model=W.QComboBox()
        self.model.addItem("Gemini 3.8 Flash","gemini-3.8-flash")
        self.model.addItem("Gemini 3.5 Flash-Lite","gemini-3.5-flash-lite")
        self.model.addItem("Gemini 3.1 Flash-Lite","gemini-3.1-flash-lite")
        settings.addRow(t("Model|Модель"),self.model)
        self.retries=spin(2)
        settings.addRow(t("Ponowienia (0–2)|Повтори (0–2)"),self.retries)
        self.auto=W.QCheckBox(t("Automatycznie po dodaniu PDF|Автоматично після додавання PDF"))
        settings.addRow(self.auto)
        warning=item(t("Po włączeniu: płatne rozpoznawanie bez kolejnego pytania. Do Google trafią wybrane strony faktur.|Після ввімкнення платне розпізнавання запускається без додаткового запиту. Вибрані сторінки фактур передаються Google."))
        warning.setWordWrap(True)
        settings.addRow(warning)
        self.token=W.QLineEdit()
        self.token.setEchoMode(W.QLineEdit.Password)
        settings.addRow(t("Nowy klucz|Новий ключ"),self.token)
        for label,cb in (("Zapisz ustawienia AI|Зберегти налаштування ШІ",self.save_settings),
                         ("Sprawdź zapisany model|Перевірити збережену модель",self.check)):
            b=W.QPushButton(t(label))
            b.clicked.connect(cb)
            settings.addRow(b)
        button(line(layout),t("Odśwież konta|Оновити облікові записи"),self.refresh)
        self.load(self.client.profile)

    def permissions(self):
        self.firms.setEnabled(self.role.currentData()!="admin")
        for key in ("approve","export"):
            self.flags[key].setEnabled(self.role.currentData()!="assistant")

    def load(self,data):
        t=self.t
        uid=self.users.currentData()
        self.users.blockSignals(True)
        self.users.clear()
        for person in data["users"] or []:
            self.users.addItem(person["email"],person["uid"])
        self.users.setCurrentIndex(max(0,self.users.findData(uid)))
        self.users.blockSignals(False)
        self.choose()
        self.monthly.setValue(data["monthly"]/USD)
        self.retries.setValue(data["retries"])
        self.auto.setChecked(data["automatic"])
        self.model.setCurrentIndex(self.model.findData(data["model"]))
        self.token.clear()
        self.token.setPlaceholderText(t("Zapisany · wpisz, aby zmienić|Збережено · введіть для заміни") if data["configured"] else t("Brak klucza|Ключ відсутній"))
        indicator(t,self.bar,data["budget"])

    def choose(self):
        if not self.users.currentData():
            return
        user=next(x for x in self.client.profile["users"] if x["uid"]==self.users.currentData())
        self.role.setCurrentIndex(max(0,self.role.findData(user.get("role"))))
        for key,field in self.flags.items():
            field.setChecked(user.get(key,key=="active"))
        for key,field in self.values.items():
            field.setValue(user.get(key,dict(daily=5*USD,monthly=25*USD,documents=1000,pages=3000)[key])/(USD if key in ("monthly","daily") else 1))
        self.firms.clear()
        for firm in self.client.firms:
            entry=W.QListWidgetItem(firm["name"]+" · "+str(firm["year"]),self.firms)
            entry.setData(Qt.UserRole,firm["id"])
            entry.setCheckState(Qt.Checked if firm["id"] in user["firms"] else Qt.Unchecked)
        self.permissions()

    def save_user(self):
        payload=dict(uid=self.users.currentData(),role=self.role.currentData(),
                     firms=[x.data(Qt.UserRole) for x in [self.firms.item(i) for i in range(self.firms.count())] if x.checkState()==Qt.Checked])
        payload.update({k:v.isChecked() and v.isEnabled() for k,v in self.flags.items()})
        payload.update({k:round(v.value()*(USD if k in ("monthly","daily") else 1)) for k,v in self.values.items()})
        self.q.run(lambda:self.client.workspace_rpc("member",**payload),self.saved)

    def saved(self,data):
        self.load(data)
        self.q.info.setText(self.t("Zapisano|Збережено"))

    def refresh(self):
        self.q.run(self.client.workspace_rpc,self.load)

    def save_settings(self):
        key=self.token.text().strip()
        self.token.clear()
        values=dict(model=self.model.currentData(),monthly=round(self.monthly.value()*USD),
                    retries=self.retries.value(),automatic=self.auto.isChecked())
        def send():
            if key:
                self.client.edge("key",secret=key)
            return self.client.workspace_rpc("settings",**values)
        self.q.run(send,self.saved)

    def check(self):
        self.q.run(lambda:self.client.edge("check"),lambda _:self.q.info.setText(self.t("Model dostępny|Модель доступна")))


METRICS={
    "invoices":"Faktury|Фактури","pdfs":"PDF","pages":"Strony|Сторінки","calls":"Wywołania Gemini|Виклики Gemini",
    "inputs":"Tokeny wejściowe|Вхідні токени","outputs":"Tokeny wyjściowe|Вихідні токени","total":"Wszystkie tokeny|Усі токени",
    "spent":"Koszt USD|Витрати USD","reserved":"Rezerwacje USD|Резерви USD","per_doc":"USD / faktura|USD / фактура",
    "per_page":"USD / strona|USD / сторінка","retries":"Ponowienia|Повтори","errors":"Błędy|Помилки",
    "duration":"Średnio ms / wywołanie|Середнє мс / виклик","duplicates":"Duplikaty|Дублі","edits":"Ręczne poprawki|Ручні виправлення",
    "purchases":"Zakupy|Закупівлі","sales":"Sprzedaż|Продажі","advances":"Zaliczki|Аванси","corrections":"Korekty|Коректи",
    "proformas":"Pro forma|Проформи","approved":"Zatwierdzone|Затверджені","exported":"Eksportowane|Експортовані","imported":"Potwierdzony import|Підтверджені імпорти"
}


def values(raw):
    row={k:raw.get(k) or 0 for k in METRICS}
    row["total"]=row["inputs"]+row["outputs"]
    for k in ("spent","reserved"):
        row[k]/=USD
    for k,div in (("per_doc","invoices"),("per_page","pages")):
        row[k]=round(row["spent"]/row[div],6) if row[div] else None
    if not raw.get("duration"):
        row["duration"]=None
    return row


class Plot(W.QWidget):
    def __init__(self):
        super().__init__()
        self.points=[]
        self.setMinimumHeight(155)

    def paintEvent(self,event):
        p=QPainter(self)
        p.fillRect(self.rect(),QColor("#f5f9ff"))
        if self.points:
            n=len(self.points)
            w=(self.width()-52)/max(n,5)
            peak=max(v for _,v in self.points)
            p.setPen(QColor("#174373"))
            p.drawText(10,18,str(peak))
            for i,(day,v) in enumerate(self.points):
                h=int((self.height()-52)*v/(peak or 1))
                x=int(30+i*w)
                p.fillRect(x,self.height()-26-h,max(1,int(w*.78)),h,QColor("#1975cd"))
                if i%max(1,int(94/w)+1)==0:
                    p.drawText(min(x,self.width()-90),self.height()-6,day)
        p.end()


def excel(path,headers,rows,summary):
    import xlsxwriter
    with xlsxwriter.Workbook(path,{"strings_to_formulas":False,"strings_to_urls":False}) as book:
        ws=book.add_worksheet("InvoiceImport")
        title=book.add_format({"bold":True,"font_color":"white","bg_color":"#10467b"})
        ws.write_row(0,0,headers,title)
        for i,row in enumerate(rows,1):
            ws.write_row(i,0,row)
        ws.freeze_panes(1,1)
        ws.set_column(0,len(headers)-1,23)
        ws.autofilter(0,0,len(rows),len(headers)-1)
        for i,(key,value) in enumerate(summary,len(rows)+3):
            ws.write(i,0,key,title)
            ws.write(i,1,value)


class Analytics:
    def __init__(self,q,layout):
        self.q,self.t=q,q.t
        t=q.t
        filters=line(layout)
        self.period=W.QComboBox()
        self.period.addItems([t(x) for x in ("Miesiąc|Місяць","Dzień|День","Rok|Рік","Zakres|Період")])
        self.start,self.end=W.QDateEdit(QDate.currentDate()),W.QDateEdit(QDate.currentDate())
        self.user,self.firm=W.QComboBox(),W.QComboBox()
        self.user.addItem(t("Wszyscy pracownicy|Усі працівники"),None)
        for user in q.client.profile.get("users") or []:
            self.user.addItem(user["email"],user["uid"])
        self.user.setVisible(q.client.role=="admin")
        self.firm.addItem(t("Wszystkie firmy|Усі фірми"),None)
        for firm in q.client.firms:
            self.firm.addItem(firm["name"]+" · "+str(firm["year"]),firm["id"])
        for control in (self.user,self.firm):
            control.setMaximumWidth(320)
        for control in (self.start,self.end):
            control.setCalendarPopup(True)
            control.setDisplayFormat("yyyy-MM-dd")
        for control in (self.period,self.start,self.end,self.user,self.firm):
            filters.addWidget(control)
        self.period.currentIndexChanged.connect(self.dates)
        self.start.dateChanged.connect(self.dates)
        self.dates()
        button(filters,t("Pokaż|Показати"),self.refresh,True)
        self.download=button(filters,"Excel",self.export)
        self.download.setEnabled(False)
        self.bar=W.QProgressBar()
        layout.addWidget(self.bar)
        header=line(layout)
        self.summary=item("")
        header.addWidget(self.summary,1)
        self.chart=W.QComboBox()
        for key in ("spent","invoices","pages","calls","errors","edits","total"):
            self.chart.addItem(t(METRICS[key]),key)
        header.addWidget(self.chart)
        self.plot=Plot()
        layout.addWidget(self.plot,1)
        self.grid=W.QTableWidget()
        self.grid.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        self.grid.verticalHeader().hide()
        self.grid.setAlternatingRowColors(True)
        layout.addWidget(self.grid,2)
        layout.addWidget(item(t("Od wersji 1.1 · dni aktywności · czas wywołania Gemini · koszt według tokenów · rezerwacje poza kosztem|Від версії 1.1 · дні активності · час виклику Gemini · вартість за токенами · резерви окремо")))
        self.chart.currentIndexChanged.connect(self.draw)
        self.data=[]

    def dates(self):
        day=self.start.date()
        mode=self.period.currentIndex()
        self.end.setEnabled(mode==3)
        if mode<3:
            self.end.setDate([QDate(day.year(),day.month(),day.daysInMonth()),day,QDate(day.year(),12,31)][mode])

    def refresh(self):
        t=self.t
        day=self.start.date()
        mode=self.period.currentIndex()
        if mode==0:
            day=QDate(day.year(),day.month(),1)
        if mode==2:
            day=QDate(day.year(),1,1)
        if day>self.end.date() or day.daysTo(self.end.date())>3660:
            self.q.info.setText(t("Sprawdź zakres dat (do 10 lat)|Звірте період (до 10 років)"))
            return
        params=dict(start=day.toString(Qt.ISODate),end=self.end.date().toString(Qt.ISODate),uid=self.user.currentData(),firm=self.firm.currentData())
        self.filters=[(t("Okres|Період"),params["start"]+" — "+params["end"]),(t("Firma|Фірма"),self.firm.currentText()),
                      ("Email",self.user.currentText() if self.q.client.role=="admin" else self.q.client.email)]
        self.download.setEnabled(False)
        self.q.run(lambda:self.q.client.workspace_rpc("analytics",**params),self.render)

    def render(self,result):
        t=self.t
        b=result["budget"]
        self.q.client.profile["budget"]=b
        indicator(t,self.bar,b)
        self.data=[(r["day"] or t("Razem|Разом"),values(r)) for r in result["rows"]]
        total=self.data[0][1]
        forecast=t("Prognoza miesiąca z rezerwami|Прогноз місяця з резервами")
        self.summary.setText(f"{t(METRICS['invoices'])}   {total['invoices']}     ·     Gemini   ${total['spent']:.6f}    ·    {forecast}   ${b['forecast']/USD:.2f}")
        self.extra=self.filters+[(forecast,b["forecast"]/USD),(t("Dostępne teraz|Доступно зараз"),b["remaining"]/USD),
            (t("Pozostało w firmie|Залишок підприємства"),b["orgLeft"]/USD)]
        self.headers=[t("Dzień|День")]+[t(k) for k in METRICS.values()]
        self.rows=[[day,*row.values()] for day,row in self.data]
        grid=self.grid
        grid.setColumnCount(len(self.headers))
        grid.setHorizontalHeaderLabels(self.headers)
        grid.setRowCount(len(self.rows))
        for i,row in enumerate(self.rows):
            for j,value in enumerate(row):
                cell=W.QTableWidgetItem("—" if value is None else f"{value:.6f}" if isinstance(value,float) else str(value))
                if i==0:
                    cell.setBackground(QColor("#dcecff"))
                grid.setItem(i,j,cell)
        grid.resizeColumnsToContents()
        self.download.setEnabled(True)
        if self.q.client.profile.get("incomplete"):
            self.draw()
            self.q.info.setText(t("Nie wszystkie zdarzenia lokalne zapisano|Частину локальних подій не записано"))
            return
        self.q.info.setText(self.extra[0][1]+"     ·     "+self.extra[1][1]+"     ·     "+self.extra[2][1])
        self.draw()

    def draw(self):
        self.plot.points=[(day,row[self.chart.currentData()] or 0) for day,row in self.data[1:]]
        self.plot.update()

    def export(self):
        path,_=W.QFileDialog.getSaveFileName(self.q,"Excel","InvoiceImport.xlsx","Excel (*.xlsx)")
        if path:
            try:
                excel(path,self.headers,self.rows,self.extra)
            except Exception:
                self.q.info.setText(self.t("Zamknij plik i sprawdź dostęp do folderu|Закрийте файл і перевірте доступ до папки"))

