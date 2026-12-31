"""Login and company import. Files stay local until the preview is accepted."""
from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt
from .cloud import Client, prepare


class Companies(W.QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.client=Client()
        self.t=t=parent.t
        self.setWindowTitle(t("Firmy · InvoiceImport|Фірми · InvoiceImport"))
        self.setMinimumWidth(530)
        box=W.QVBoxLayout(self)
        self.auth=W.QGroupBox(t("Konto pracownika|Обліковий запис працівника"))
        box.addWidget(self.auth)
        form=W.QFormLayout(self.auth)
        self.email=W.QLineEdit()
        self.password=W.QLineEdit()
        self.password.setEchoMode(W.QLineEdit.Password)
        from . import preferences
        from PySide6.QtGui import QIcon, QPixmap
        icon=QPixmap()
        icon.loadFromData(b'<svg width="24" height="24" xmlns="http://www.w3.org/2000/svg"><path d="M2 12Q12 -3 22 12Q12 27 2 12Z" stroke="#154d81" fill="none" stroke-width="2"/><circle cx="12" cy="12" r="4" fill="#154d81"/></svg>')
        self.eye=W.QToolButton(self.password)
        self.eye.setIcon(QIcon(icon))
        self.eye.setAutoRaise(True)
        self.eye.setToolTip(t("Przytrzymaj, aby pokazać hasło|Утримуйте, щоб показати пароль"))
        self.eye.setFixedSize(27,24)
        self.eye.pressed.connect(lambda:self.password.setEchoMode(W.QLineEdit.Normal))
        self.eye.released.connect(lambda:self.password.setEchoMode(W.QLineEdit.Password))
        inside=W.QHBoxLayout(self.password)
        inside.setContentsMargins(0,0,4,0)
        inside.addStretch()
        inside.addWidget(self.eye)
        self.password.setTextMargins(0,0,32,0)
        self.remember=W.QCheckBox(t("Zapamiętaj mnie na tym urządzeniu|Запам’ятати мене на цьому пристрої"))
        email,password=preferences.credentials()
        self.email.setText(email)
        self.password.setText(password)
        self.remember.setChecked(bool(password))
        self.forget=W.QPushButton(t("Usuń zapisane dane|Видалити збережені дані"))
        def forget():
            try:
                preferences.save_login()
            except OSError:
                self.status.setText(t("Nie można usunąć danych|Не вдалося видалити дані"))
                return
            self.email.clear()
            self.password.clear()
            self.remember.setChecked(False)
        self.forget.clicked.connect(forget)
        form.addRow("Email",self.email)
        form.addRow(t("Hasło|Пароль"),self.password)
        form.addRow(self.remember,self.forget)
        login=W.QPushButton(t("Zaloguj|Увійти"))
        signup=W.QPushButton(t("Utwórz konto|Зареєструватися"))
        form.addRow(signup,login)
        login.clicked.connect(lambda:self.sign(False))
        signup.clicked.connect(lambda:self.sign(True))
        self.settings=W.QPushButton(t("Ustawienia · widoczne firmy|Налаштування · видимі фірми"))
        self.settings.hide()
        self.settings.clicked.connect(self.visibility)
        box.addWidget(self.settings)
        self.list=W.QListWidget()
        self.list.hide()
        self.selected=None
        self.open_button=W.QPushButton(t("Otwórz firmę|Відкрити фірму"))
        self.open_button.hide()
        self.open_button.setEnabled(False)
        self.list.currentRowChanged.connect(lambda i:self.open_button.setEnabled(i>=0))
        self.open_button.clicked.connect(self.open_company)
        box.addWidget(self.list)
        box.addWidget(self.open_button)

        self.group=W.QGroupBox(t("Dodaj firmę|Додати фірму"))
        self.group.hide()
        box.addWidget(self.group)
        form=W.QFormLayout(self.group)
        self.inputs=[]
        for title in ("Nazwa|Назва","NIP","Rok|Рік","Plan kont · PDF|План рахунків · PDF",
                      "Kontrahenci · TXT|Контрагенти · TXT"):
            field=W.QLineEdit()
            self.inputs.append(field)
            if len(self.inputs)<=3:
                form.addRow(t(title),field)
            else:
                button=W.QPushButton(t(title))
                ext="PDF (*.pdf)" if len(self.inputs)==4 else "TXT (*.txt)"
                button.clicked.connect(lambda _,f=field,e=ext:self.pick(f,e))
                form.addRow(button,field)
        for f in self.inputs[1:3]:
            f.setPlaceholderText(t("Automatycznie z PDF|Автоматично з PDF"))
        self.add=W.QPushButton(t("Sprawdź i dodaj|Перевірити й додати"))
        self.add.clicked.connect(self.create)
        form.addRow(self.add)
        self.status=W.QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        login.setDefault(True)

    def open_company(self):
        item=self.list.currentItem()
        if not item or item.isHidden():
            return
        self.selected=item.data(Qt.UserRole+1)
        self.accept()

    def apply_visibility(self):
        first=None
        for i in range(self.list.count()):
            item=self.list.item(i)
            item.setHidden(item.data(Qt.UserRole) in self.client.hidden)
            if first is None and not item.isHidden():
                first=i
        self.list.setCurrentRow(first if first is not None else -1)

    def visibility(self):
        dialog=W.QDialog(self)
        dialog.setWindowTitle(self.settings.text())
        dialog.setMinimumWidth(460)
        layout=W.QVBoxLayout(dialog)
        options=W.QListWidget()
        layout.addWidget(options)
        for i in range(self.list.count()):
            source=self.list.item(i)
            opt=W.QListWidgetItem(source.text(),options)
            opt.setData(Qt.UserRole,source.data(Qt.UserRole))
            opt.setCheckState(Qt.Unchecked if source.isHidden() else Qt.Checked)
        all_button=W.QPushButton(self.t("Pokaż wszystkie|Показати всі"))
        def show_all():
            for i in range(options.count()):
                options.item(i).setCheckState(Qt.Checked)
        all_button.clicked.connect(show_all)
        layout.addWidget(all_button)
        buttons=W.QDialogButtonBox(W.QDialogButtonBox.Save|W.QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec()!=W.QDialog.Accepted:
            return
        hidden=[options.item(i).data(Qt.UserRole) for i in range(options.count())
                if options.item(i).checkState()==Qt.Unchecked]
        def saved(_):
            self.client.hidden=set(hidden)
            self.apply_visibility()
            self.status.setText(self.t("Zapisano widok|Вигляд збережено"))
        self.run(lambda:self.client.call("/rest/v1/rpc/save_visibility",dict(hidden=hidden)),saved)

    def pick(self,field,ext):
        path,_=W.QFileDialog.getOpenFileName(self,"InvoiceImport","",ext)
        if path:
            field.setText(path)

    def run(self,fn,done):
        from .window import Task
        self.setEnabled(False)
        self.status.setText(self.t("Przetwarzanie…|Обробка…"))
        self.worker=Task(fn)
        def finish():
            result=self.worker.result
            self.worker.deleteLater()
            self.worker=None
            self.setEnabled(True)
            self.status.clear()
            if isinstance(result,Exception):
                message={"login":"Sprawdź email, hasło i potwierdzenie|Перевірте пошту, пароль і підтвердження",
                         "duplicate":"Firma lub pozycja już istnieje|Фірма або позиція вже існує",
                         "role":"Brak dostępu|Немає доступу",
                         "limit":"Spróbuj później|Спробуйте пізніше",
                         "request":"Sprawdź dane i sesję|Перевірте дані й сеанс"}.get(str(result))
                if isinstance(result,OSError):
                    message="Sprawdź pliki i połączenie|Перевірте файли й з’єднання"
                self.status.setText(self.t(message or "Sprawdź NIP, rok i format PDF/TXT|Перевірте NIP, рік і формат PDF/TXT"))
            else:
                done(result)
        self.worker.finished.connect(finish)
        self.worker.start()

    def reject(self):
        if not getattr(self,"worker",None):
            super().reject()

    def closeEvent(self,event):
        if getattr(self,"worker",None):
            event.ignore()
        else:
            super().closeEvent(event)

    def sign(self,signup):
        email=self.email.text().strip()
        password=self.password.text()
        self.password.clear()
        if not email or not password:
            self.status.setText(self.t("Podaj email i hasło|Введіть пошту й пароль"))
            return
        def done(rows):
            if signup:
                self.status.setText(self.t("Potwierdź email i zaloguj się|Підтвердьте пошту й увійдіть"))
                return
            from . import preferences
            try:
                preferences.save_login(email,password if self.remember.isChecked() else "")
            except OSError:
                W.QMessageBox.warning(self,"InvoiceImport",self.t("Nie udało się zmienić zapisanych danych|Не вдалося змінити збережені дані"))
            self.auth.hide()
            self.list.show()
            self.open_button.show()
            for row in rows:
                self.show_row(row)
            self.apply_visibility()
            self.settings.setVisible(self.client.role in ("admin","manager"))

            self.group.setVisible(self.client.role in ("admin","manager"))
            self.status.setText(self.t(self.client.role) or self.t("Brak przydzielonej roli|Роль ще не призначено"))
        self.run(lambda:self.client.login(email,password,signup),done)

    def show_row(self,row):
        item=W.QListWidgetItem(f"{row['name']}   ·   {row['nip']}   ·   {row['year']}")

        item.setData(Qt.UserRole,row["id"])
        item.setData(Qt.UserRole+1,{k:row[k] for k in ("id","name","nip","year")})
        self.list.addItem(item)
        self.list.setCurrentItem(item)

    def create(self):
        args=[f.text().strip() for f in self.inputs]
        def preview(data):
            flagged=sum(bool(c["address"].get("needsReview")) for c in data["contractors"])
            message=(f"{data['name']} · {data['nip']} · {data['year']}\n"+
                     self.t("Konta|Рахунки")+f"  {len(data['accounts'])}\n"+
                     self.t("Kontrahenci|Контрагенти")+f"  {len(data['contractors'])}\n\n"+
                     self.t("Adresy do sprawdzenia|Адреси на перевірку")+f"  {flagged}\n"+
                     self.t("Zapisać dane w Supabase?|Зберегти дані в Supabase?"))
            if W.QMessageBox.question(self,"InvoiceImport",message,W.QMessageBox.Yes|W.QMessageBox.No,
                                      W.QMessageBox.No)!=W.QMessageBox.Yes:
                return
            def saved(company_id):
                self.client.firms.append(dict(id=company_id,name=data["name"],nip=data["nip"],year=data["year"]))
                self.show_row(self.client.firms[-1])
                for f in self.inputs:
                    f.clear()
                self.status.setText(self.t("Firma dodana. Sprawdź historię ID.|Фірму додано. Звірте історію ID."))
            self.run(lambda:self.client.create(data),saved)
        self.run(lambda:prepare(*args),preview)
