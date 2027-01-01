"""Read-only account suggestions for a reference plan. Never approve postings."""
from pathlib import Path
import re
import pymupdf as pdf
from . import chart, rules
from .checks import inspect_invoice
from .postings import check_balance
from .validate import amount
from .domain import nip, require


def read_plan(path):
    pages = []
    with pdf.open(path) as src:
        require(not src.needs_pass and 0 < len(src) <= 100, "plan")
        for page in src:
            text = page.get_text()
            groups = {}
            for x,y,_,_,word,*_ in page.get_text("words"):
                if 75 <= y <= 540:
                    key = next((k for k in groups if abs(k-y)<2), y)
                    groups.setdefault(key, []).append((x,word))
            pages.append((text,[sorted(row) for _,row in sorted(groups.items())]))
    year = re.search(r"ROK:[ \t]*([0-9]{4})",pages[0][0])
    tax = re.search(r"NIP:\s*([0-9]{10})",pages[0][0])
    require(year and tax, "plan")
    if not re.fullmatch(r"[0-9]{3}(?:-[0-9]+)*", pages[0][1][0][0][1]) or pages[0][1][0][0][0]>20:
        return chart.parse(pages, dict(nip=tax[1],firmId="reference"), year[1])
    accounts = {}
    for text, rows in pages:
        require(re.findall(r"ROK:[ \t]*([0-9]{4})",text)==[year[1]] and
                re.findall(r"NIP:\s*([0-9]{10})",text)==[tax[1]] and "Plan kont" in text,"plan")
        for row in rows:
            x,code = row[0]
            if x>310:
                continue
            if code.endswith("-x"):
                require(code[:-2] in accounts, "directory")
                accounts[code[:-2]]["directory"] = " ".join(w for pos,w in row[1:] if pos<310)
                continue
            parent = code.rpartition("-")[0]
            require(re.fullmatch(r"[0-9]{3}(?:-[0-9]+)*",code) and code not in accounts
                    and (not parent or parent in accounts),"account")
            title = " ".join(w for pos,w in row if 320<=pos<710)
            accounts[code] = dict(code=code, name=title, parent=parent, directory="", postingAllowed=None)
            if parent:
                accounts[parent]["postingAllowed"] = False
    return dict(nip=nip(tax[1]),year=year[1],accounts=list(accounts.values()))


def directory(path, owner, wanted):
    header,*blocks = Path(path).read_bytes().decode("latin1").replace("\r","").split("\nKontrahent{\n")

    def field(block,key):
        matches = re.findall(r"^[ \t]*"+key+r"[ \t]*=(.*)$",block,re.M)
        require(len(matches)==1,"directory")
        return matches[0].strip()

    require(nip(field(header,"NIP"))==owner and blocks, "directory")
    matches = {nip(tax):[] for tax in wanted}
    for block in blocks:
        try:
            tax = nip(field(block,"NIP"))
        except ValueError:
            continue
        if tax in matches and field(block,"aktywny")=="1":
            pos = field(block,"pozycja")
            require(pos.isascii() and pos.isdigit() and int(pos)>0,"directory")
            matches[tax].append(int(pos))
    return matches

# Descriptions refine broad model categories for this reference preview only.
KEYWORDS = (
    # Existing F2 purchase classes. Resolve each line separately against the firm's plan.
    (r"\b(?:reklam(?:a|y|ę|owe|owa|owych)|tworzenie reklam|pakiet promowań|ogłoszenie na)\b", "advert"),
    (r"\b(?:internet biznes|stałe ip publiczne|dostęp do internetu)\b", "internet"),
    (r"\b(?:energia elektryczna|energii elektrycznej)\b", "electric"),
    (r"\b(?:paliwo gazowe|gazu ziemnego)\b", "gas"),
    (r"\bus[łl]?ugi ksi[ęe]gowe\b", "books"),
    (r"\babonament monitorowania\b", "monitor"),
    (r"\bodczyt danych z (?:tachografu|karty kierowcy)\b", "tachograph"),
    (r"\b(?:czynsz|wynajem|najem) (?:lokalu|nieruchomości|pomieszczenia)\b", "rent"),
    (r"leasing", "leasing"),
    (r"(?:serwis|napraw|remont).*(?:samoch|przyczep|pojazd|ciągnik)", "repairs"),
    (r"przepływomierz|części zapasowe|filtr (?:oleju|powietrza)", "parts"),
    (r"ściereczk|czyściwo", "supplies"),
)
TITLES = {"leasing": "rata leasingowa", "repairs": "remont samochodów",
          "parts": "części zapasowe", "supplies": "materiały pomocnicze",
          "fuel": "paliwo", "transport": "usługa transportowa", "telecom": "usługi telekomunikacyjne",
          "vat": "rozliczenie naliczonego vat"}


def title(text):
    return text.translate(str.maketrans("áĊĪĞüĔ","łężśćń")).casefold()


def preview(plan, matches, owner, year, doc, split=None):
    """Separate illustration, never a P5 draft or a source of FK IDs."""
    warnings = ["illustration"]
    if owner != plan["nip"]:
        warnings.append("foreign_firm")
    if year != plan["year"]:
        warnings.append("wrong_plan")
    direction, errors = inspect_invoice(dict(nip=owner), doc, year)
    if errors or direction!="purchase" or doc["kind"]!="invoice":
        return warnings + (errors or ["unsupported_kind"]), []
    seller = nip(doc["seller"]["nip"])
    ids = matches.get(seller, [])
    if len(ids)!=1:
        warnings.append("incomplete_card")
    index = {a["code"]:a for a in plan["accounts"]}
    def find(key):
        return [code for code,a in index.items() if a["postingAllowed"] is not False
                and not a["directory"] and TITLES[key] in title(a["name"])]
    policy = dict(basis="net",categories={key:find(key) for key in TITLES if key!="vat"})
    items = []
    for row in doc["items"]:
        category = next((key for pattern,key in KEYWORDS
                         if re.search(pattern,row.get("description",""),re.I)),row.get("category"))
        items.append(dict(row,category=category))
    try:
        require(all(row.get("description","").strip() for row in items),"description")
        allocations = rules._allocate(dict(doc,items=items),policy,split)
        rows = []
        vat = find("vat")
        for code,value in allocations:
            account = index.get(code)
            require(account and account["postingAllowed"] is not False and not account["directory"]
                    and code not in vat and code.startswith(("3","4","5")),"missing_account")
            rows.append(dict(side="WN",account=code,name=title(account["name"]),amount=format(value,".2f")))
        if amount(doc["vat"]):
            require(len(vat)==1,"ambiguous_account")
            rows.append(dict(side="WN",account=vat[0],name=title(index[vat[0]]["name"]),amount=doc["vat"]))
        base = "202-3-1"
        require(base in index and "kontrahen" in index[base]["directory"].lower(),"settlement_account")
        suffix = str(ids[0]) if len(ids)==1 and owner==plan["nip"] else "K"
        rows.append(dict(side="MA",account=base+"-"+suffix,name="Dostawcy",amount=doc["gross"]))
        check_balance(rows,doc["gross"])
        return warnings, rows
    except ValueError as exc:
        return warnings+[str(exc) or "amounts"], []
