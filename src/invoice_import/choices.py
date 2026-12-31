"""Translate stored classification values without changing accounting codes."""
from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt
from .gemini import CATEGORIES

CHOICES = {
    "payment":dict(transfer="Przelew|Переказ",cash="Gotówka|Готівка",card="Karta|Картка",other="Inna|Інше"),
    "supply":dict(goods="Towar|Товар",service="Usługa|Послуга",mixed="Mieszana|Змішано",unknown="Nieznane|Невідомо"),
    "category":dict(zip(CATEGORIES,("Paliwo|Пальне","Materiały|Матеріали","Towary|Товари","Energia|Енергія",
        "Najem|Оренда","Transport|Транспорт","Naprawy|Ремонт","Biuro|Офіс","Części|Запчастини",
        "Zaopatrzenie|Постачання","Leasing|Лізинг","Telekomunikacja|Зв’язок","Usługi|Послуги",
        "Żywność|Харчування","Wyposażenie|Обладнання","Inne|Інше"))),
    "reverseCharge":dict(yes="Tak|Так",no="Nie|Ні",unknown="Nieznane|Невідомо")
}
CHOICES["foreignVat"]=CHOICES["reverseCharge"]


class Select(W.QComboBox):
    def __init__(self,key,t,parent=None):
        super().__init__(parent)
        self.t,self.mapping=t,CHOICES[key]
        self.addItem("—","")
        for code,title in self.mapping.items():
            self.addItem(t(title),code)

    def translate(self):
        for i in range(1,self.count()):
            value=self.itemData(i)
            self.setItemText(i,self.t(self.mapping.get(value,value)))

    def clear(self):
        self.setCurrentIndex(0)

    def text(self):
        return self.currentData() or ""

    def setText(self,value):
        value=value or ""
        if self.findData(value)<0:
            self.addItem(value,value)
        self.setCurrentIndex(self.findData(value))


class Classification(W.QStyledItemDelegate):
    def __init__(self,table,key,t):
        super().__init__(table)
        self.key,self.t=key,t

    def displayText(self,value,locale):
        return self.t(CHOICES[self.key].get(value,value)) if value else ""

    def createEditor(self,parent,option,index):
        return Select(self.key,self.t,parent)

    def setEditorData(self,editor,index):
        editor.setText(index.data())

    def setModelData(self,editor,model,index):
        model.setData(index,editor.text(),Qt.EditRole)


def install(table,columns,t):
    for j,key in enumerate(columns):
        if key in CHOICES:
            table.setItemDelegateForColumn(j,Classification(table,key,t))
