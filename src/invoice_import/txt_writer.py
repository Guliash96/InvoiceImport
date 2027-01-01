"""Symfonia 27 saldeofk.ams, CP1250 with CRLF."""
from decimal import Decimal
from .domain import nip, require
from .validate import vat_rate

_TRANSLATE=str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ","acelnoszzACELNOSZZ")


def render(owner,direction,records):
    require(records and direction in ("purchase","sale"),"direction")
    lines=[]

    def start(section,fields):
        lines.append(section+"{")
        for key,value in fields.items():
            require(isinstance(value,str) and value.isprintable() and value==value.strip()
                    and (value or key in ("Datawpl","okres")) and not set("{}=").intersection(value)
                    and len(value.encode("cp1250"))<=200,"unsafe_field")
            lines.append(key+"="+value.translate(_TRANSLATE))

    def block(section,**fields):
        start(section,fields)
        lines.append("}")

    def money(value):
        return format(Decimal(value),".2f")

    block("Info",**{"Wersja szablonu":"4","Wersja_programu":"90","NazwaProgramu":"InvoiceImport"})
    sale=direction=="sale"
    title="F vat  PL PLN "+("sprzedaz" if sale else "zakup")
    for rec in records:
        d,c,policy=rec["doc"],rec["card"],rec["policy"]
        require(rec["direction"]==direction and nip(d["seller" if sale else "buyer"]["nip"])==owner["nip"],
                "foreign_firm")
        dates=d["dates"]
        street=c["street"]+" "+c["house"]+("/"+c["unit"] if c.get("unit") else "")
        link={"khfk":c["position"]} if c["position"] else {}
        partner={"fk_ident":c["position"]} if c["position"] else {}
        person="personRef" in c
        if person:
            from .fk_cards import check_person
            require(sale,"firm")
            check_person(d["buyer"],c)
        block("Kontrahent",id=c["txtId"],kod=c["name"][:30].rstrip(),nazwa=c["name"],**({} if person else {"nip":c["nip"]}),
              **link,kodpocz=c["postalCode"],miejscowosc=c["city"],ulica=street,krajKod="PL")
        label=d.get("description") or policy.get("description") or (
            "Zaliczka" if d["kind"]=="advance" else "Sprzedaz" if sale else "Zakup")
        start("Dokument",{"obsluguj jak":title,"symbol FK":title,"FK nazwa":d["number"],
              "rodzaj_dok":"sprzedaży" if sale else "zakupu","naliczenie_VAT":"0",
              "data":dates["issue"],"datasp":dates["operation"],"Datawpl":"" if sale else dates["received"],
              "plattermin":dates["due"],"kwota":money(d["gross"]),"opis FK":label})
        block("dane nabywcy",khid=c["txtId"],**({} if person else {"khnip":c["nip"]}),**partner,khnazwa=c["name"],
              khkodpocz=c["postalCode"],khmiasto=c["city"],khadres=street,khkrajKod="PL")
        settlement=policy["settlement"]+"-"+(c["position"] or "K")
        other=[p for p in rec["postings"] if p["account"]!=settlement]
        partners=[p for p in rec["postings"] if p["account"]==settlement]
        require(len(partners)==1 and other,"settlement_account")
        other.insert(0 if sale else 1,partners[0])
        for i,p in enumerate(other,1):
            code=policy["settlement"]+"-K" if p["account"]==settlement else p["account"]
            block("zapis",strona=p["side"],konto=code,kwota=money(p["amount"]),IdDlaRozliczen=str(i),
                  NumerDok=d["number"],opis=label,Pozycja="0",ZapisRownolegly="0")
        for g in d["vatGroups"]:
            rate=vat_rate(g["rate"])
            require(rate in ("23","8","5","0","ZW"),"unsupported_vat")
            zw=rate=="ZW"
            start("rejestr",dict(skrot="F vat PL PLN "+rate.lower(),stawka="-1" if zw else rate,
                  ABC="A",metoda_vat="0",okres="",netto=money(g["net"]),vat=money(g["vat"]),
                  brutto=money(g["gross"])))
            if zw:
                block("pozycja vat",stawka="-1",stawka_pl="-1",wartosc=money(g["net"]))
            lines.append("}")
        block("transakcja",idDlaRozliczen="1" if sale else "2",termin=dates["due"])
        lines.append("}")
    return ("\r\n".join(lines)+"\r\n").encode("cp1250")
