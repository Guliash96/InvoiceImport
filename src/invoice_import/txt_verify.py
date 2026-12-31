"""Symfonia 27 saldeofk.ams, CP1250 with CRLF."""
from collections import defaultdict
from decimal import Decimal
import re
from .domain import nip, require
from .trade import signals


def parse(raw, direction):
    eol = b"\r\n"
    require(raw.endswith(eol) and not raw.startswith(b"\xef\xbb\xbf"),"encoding")
    root = []
    stack = [(None,{},root)]
    for line in raw[:-len(eol)].split(eol):
        token = line.decode("cp1250")
        require(token and token.isprintable() and token==token.strip(),"line")
        _, fields, children = stack[-1]
        if token=="}":
            require(len(stack)>1,"closing")
            stack.pop()
        elif re.fullmatch(r"[a-zA-Z ]+\{",token):
            require(len(stack)<4,"depth")
            node = (token[:-1],{},[])
            children.append(node)
            stack.append(node)
        else:
            require(len(stack)>1 and not children and token.count("=")==1,"field")
            key,value = token.split("=")
            require(key not in fields and (value or key in ("Datawpl","okres")) and len(value)<=200 and value.strip()==value
                    and not set("{}").intersection(value),"field")
            fields[key]=value
    require(len(stack)==1 and root,"truncated")
    return root


def read_money(text):
    require(re.fullmatch(r"[0-9]{1,14}\.[0-9]{2}",text),"money")
    return Decimal(text)


def amounts(row, keys, expected):
    values = tuple(read_money(row.pop(k)) for k in keys)
    require(values==tuple(Decimal(expected[k]) for k in ("net","vat","gross"))
            and values[0]+values[1]==values[2],"totals")
    return values


def verify(raw,owner,direction,records):
    try:
        _verify(raw,owner,direction,records)
    except (KeyError,IndexError,StopIteration,TypeError) as exc:
        raise ValueError("invalid_txt") from exc


def _verify(raw,owner,direction,records):
    require(direction in ("purchase","sale") and records,"direction")
    nodes=iter(parse(raw,direction))
    require(next(nodes)==("Info",{"Wersja szablonu":"4","Wersja_programu":"90",
              "NazwaProgramu":"InvoiceImport"},[]),"header")
    purchase=direction=="purchase"
    title="F vat  PL PLN zakup" if purchase else "F vat  PL PLN sprzedaz"
    base="202-3-1" if purchase else "201-3-1"
    target="MA" if purchase else "WN"
    analytic="2" if purchase else "1"
    ids,positions,documents={},{},set()

    def fold(value):
        import unicodedata
        text=value.replace("ł","l").replace("Ł","L")
        return "".join(unicodedata.normalize("NFD",ch)[0] if ch in "ąćęńóśźżĄĆĘŃÓŚŹŻ" else ch for ch in text)

    for rec in records:
        d,c=rec["doc"],rec["card"]
        require(not d.get("conflicts") and not signals(d, direction), "tax_review")
        person="personRef" in c
        if person:
            from .fk_cards import check_person
            require(not purchase,"firm")
            identity=check_person(d["buyer"],c)
        else:
            identity=nip(c["nip"])
        dates=d["dates"]
        require(rec["direction"]==direction and d["kind"] in ("invoice","advance")
                and d["payment"]=="transfer" and d["currency"]=="PLN"
                and nip(d["buyer" if purchase else "seller"]["nip"])==owner["nip"]
                and (person or nip(d["seller" if purchase else "buyer"]["nip"])==identity),"firm")
        key=(identity,fold(d["number"]).upper())
        require(key not in documents,"duplicate")
        documents.add(key)
        kid=c["txtId"]
        require(re.fullmatch(r"[1-9][0-9]{4,10}",kid) and int(kid)>65535
                and ids.setdefault(kid,identity)==identity,"txt_id")
        name=fold(c["name"])
        address=fold(" ".join((c["street"],c["house"])))
        if c.get("unit"):
            address+="/"+fold(c["unit"])
        fields=dict(id=kid,kod=name[:30].rstrip(),nazwa=name,kodpocz=c["postalCode"],
                    miejscowosc=fold(c["city"]),ulica=address,krajKod="PL")
        partner=dict(khid=kid,khnazwa=name,khkodpocz=c["postalCode"],
                     khmiasto=fold(c["city"]),khadres=address,khkrajKod="PL")
        if not person:
            fields["nip"]=partner["khnip"]=identity
        if c["position"]:
            pos=c["position"]
            require(pos==str(c["fk"]) and not c.get("new")
                    and positions.setdefault(pos,kid)==kid,"directory_position")
            fields["khfk"]=partner["fk_ident"]=pos
        else:
            require(c.get("new") is True and not c.get("fk"),"directory_missing")
        require(next(nodes)==("Kontrahent",fields,[]),"card")
        tag,head,parts=next(nodes)
        gross=read_money(head.pop("kwota"))
        require(tag=="Dokument" and gross==Decimal(d["gross"])>0,"gross")
        caption=d.get("description") or rec["policy"].get("description")
        if not caption:
            caption="Zaliczka" if d["kind"]=="advance" else "Zakup" if purchase else "Sprzedaz"
        require(head=={"FK nazwa":fold(d["number"]),"symbol FK":title,"obsluguj jak":title,
                "rodzaj_dok":"zakupu" if purchase else "sprzedazy","naliczenie_VAT":"0",
                "data":dates["issue"],"datasp":dates["operation"],"Datawpl":dates["received"] if purchase else "",
                "plattermin":dates["due"],"opis FK":fold(caption)},"document")
        children=iter(parts)
        require(next(children)==("dane nabywcy",partner,[]),"partner")
        balance={"WN":Decimal(0),"MA":Decimal(0)}
        postings=iter(p for p in rec["postings"] if p["side"]!=target)
        linked=[p for p in rec["postings"] if p["side"]==target]
        require(len(linked)==1 and linked[0]["account"]==base+"-"+(c["position"] or "K")
                and Decimal(linked[0]["amount"])==gross,"analytic")
        for i in range(1,len(rec["postings"])+1):
            tag,row,sub=next(children)
            amount=read_money(row.pop("kwota"))
            if str(i)==analytic:
                side,code,value=target,base+"-K",gross
            else:
                p=next(postings)
                side,code,value=p["side"],p["account"],Decimal(p["amount"])
            require(tag=="zapis" and not sub and amount==value>0 and row==dict(strona=side,konto=code,
                    IdDlaRozliczen=str(i),NumerDok=fold(d["number"]),opis=fold(caption),
                    Pozycja="0",ZapisRownolegly="0"),"posting")
            balance[side]+=amount
        require(balance["WN"]==balance["MA"]==gross,"balance")
        totals=defaultdict(lambda:[Decimal(0)]*3)
        for item in d["items"]:
            for j,k in enumerate(("net","vat","gross")):
                totals[item["rate"]][j]+=Decimal(item[k])
        require(tuple(map(sum,zip(*totals.values())))==tuple(Decimal(d[k]) for k in ("net","vat","gross")),"sum")
        for group in d["vatGroups"]:
            tag,row,sub=next(children)
            rate=group["rate"]
            require(rate in ("23","8","5","0","ZW"),"rate")
            values=amounts(row,("netto","vat","brutto"),group)
            require(tag=="rejestr" and list(values)==totals.pop(rate),"vat_sum")
            nested=[]
            if rate=="ZW":
                nested=[("pozycja vat",dict(stawka="-1",stawka_pl="-1",wartosc=format(values[0],".2f")),[])]
            require(sub==nested and row==dict(skrot="F vat PL PLN "+rate.lower(),
                    stawka="-1" if rate=="ZW" else rate,ABC="A",metoda_vat="0",okres=""),"register")
        require(not totals and next(children)==("transakcja",dict(idDlaRozliczen=analytic,
                termin=dates["due"]),[]) and next(children,None) is None,"payment")
    require(next(nodes,None) is None,"extra_document")
