"""Parse pre-extracted Plan kont rows for the known F2 layout."""
import re

from .domain import nip, require

READER = "symfonia-2026.4/1"
INDENTS = (25.56, 39.72, 48.24)


def parse(pages, owner, year):
    owner_nip = nip(owner["nip"])
    accounts, stack, seen = [], [], set()
    company = None
    for number, (text, rows) in enumerate(pages, 1):
        header = re.findall(r"ROK:[ \t]*([0-9]{4})[ \t]*\n([^\n]+)", text)
        taxes = re.findall(r"\bNIP:\s*([0-9]{10})\b", text)
        where = f"Сторінка {number}"
        require("Plan kont" in text and text.count("ROK:") == text.count("NIP:") == 1
                and len(header) == 1 and header[0][0] == year
                and taxes == [owner_nip], where + ": перевірте NIP, рік та заголовок")
        name = header[0][1].strip()
        require(name and (company is None or company == name), where + ": змішані фірми")
        company = name
        count = 0
        for line, words in enumerate(rows, 1):
            error = f"{where}, рядок {line}: перевірте вручну або надайте структурований експорт"
            require(words, error)
            x, part = words[0]
            if any(w == "kartoteka" and pos > 700 for pos, w in words):
                label = " ".join(w for pos, w in words if pos < 310)
                require(accounts and label and not accounts[-1]["directory"] and
                        not part.isdigit() and all(pos < 310 or (310<=pos<710 and w=="Kontrahent") or w == "kartoteka"
                                                   for pos, w in words), error)
                accounts[-1]["directory"] = label
                continue
            if accounts and x>710 and part=="-" and " ".join(w for _,w in words[1:]) in (
                    "walutowe","wieloletnie","kontrola zerowego salda"):
                accounts[-1].setdefault("attributes",[]).append(" ".join(w for _,w in words[1:]))
                continue
            level = next((i for i, pos in enumerate(INDENTS) if abs(pos-x) < .8), None)
            require(level is not None and level <= len(stack) and
                    re.fullmatch("[0-9]{1,3}", part) and (level or len(part) == 3), error)
            stack = stack[:level] + [part]
            code = "-".join(stack)
            short = " ".join(w for pos, w in words[1:] if pos < 310)
            title = " ".join(w for pos, w in words if 320 <= pos < 710)
            kind = " ".join(w for pos, w in words if pos >= 710)
            require(code not in seen and short and title and kind, error)
            seen.add(code)
            accounts.append(dict(code=code, parent="-".join(stack[:-1]) or None,
                                 name=title, short=short, type=kind, page=number,
                                 directory="", postingAllowed=None))
            count += 1
        require(count and count == len(re.findall(r"^[0-9]{1,3}(?:[ \t]|$)", text, re.M)),
                where + ": не збігається кількість рахунків")
    require(accounts, "Порожній план")
    parents = {a["parent"] for a in accounts}
    for a in accounts:
        if a["code"] in parents:
            a["postingAllowed"] = False
    return dict(firmId=owner["firmId"], nip=owner_nip, year=year, company=company,
                reader=READER, pages=number, accounts=accounts)


def candidates(plan, query):
    needle = query.casefold()
    return [a for a in plan["accounts"] if any(needle in a[k].casefold()
            for k in ("code", "name", "short", "type"))]
