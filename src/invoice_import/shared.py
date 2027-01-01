"""Domestic bookings, verified Symfonia files and coordinated batch issue."""
from copy import deepcopy
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from . import fk_cards, gemini, reference, rules, txt_writer, txt_verify
from .delivery import FILES
from .domain import nip, require
from .validate import amount

ADDRESS = dict(name=None, street="ulica", house="dom", unit="lokal", postalCode="kodpocz", city="miejscowosc")
# saldeo_test.cost() labels and account checks, extended with P6 suggestions.
COST = {"rent": ("403-10", "najem"), "tachograph": ("403-7", "remont samochod"),
        "lease": ("403-15", "leasing"), "advert": ("403-", "reklam"),
        "internet": ("403-", "telekomunik"), "energy": ("402-", "energ"),
        "electric": ("402-", "energ"), "gas": ("402-", "ogrzewanie gazowe"),
        "books": ("403-", "ksiegow"), "monitor": ("403-", "pozosta")}


def state(row):
    if row.get("outcome"):
        return row["outcome"]
    if row["batch_id"]:
        return "issued"
    if (row["approval"] or {}).get("revision") == row["revision"]:
        return "ready"
    return row["fields"]["decision"] or ("draft" if row["fields"]["checked"] else "review")


def address(entry):
    return {k: (entry["address"].get(v) or "") if v else entry["name"] for k,v in ADDRESS.items()}


def tax_of(entry):
    if not entry.get("nip"):
        return ""
    try:
        return nip(entry["nip"])
    except ValueError:
        return None


def card_key(field, value):
    """Compare formatting only, retaining the registered spelling and all unit separators."""
    text = " ".join(value.casefold().split())
    if field == "name":
        text = re.sub(r"\bspółka z ograniczoną odpowiedzialnością\b", "sp. z o.o.", text)
        text = re.sub(r"\bspółka komandytowa\b", "sp.k.", text)
        return fk_cards._name(text)
    if field == "street":
        text = re.sub(r"^(?:ul\.\s*|(?:ul|ulica)\s+)", "", text)
    if field == "postalCode" and re.fullmatch(r"\d{2}-?\d{3}", text):
        return text.replace("-", "")
    return text


def align_unit(card, prior):
    """Split a combined address only if the stored house and unit prove both parts."""
    if not card.get("unit") and prior.get("unit") and prior.get("house"):
        parts = re.split(r"\s*/\s*", card.get("house", ""))
        if len(parts) == 2 and all(card_key(k, v) == card_key(k, prior[k])
                                   for k, v in zip(("house", "unit"), parts)):
            return dict(card, house=prior["house"], unit=prior["unit"])
    return card


def invoice_card(fields, role):
    return {k: (fields.get(role+k[0].upper()+k[1:]) or "").strip() for k in ADDRESS}


def same_name_city(entry, card):
    prior = address(entry)
    return all(card_key(k, card.get(k) or "") and
               card_key(k, prior[k]) == card_key(k, card[k]) for k in ("name", "city"))


def matching_cards(cards, tax, card):
    """Prefer a unique NIP. Name and city are a single secondary key."""
    if tax:
        exact = [entry for entry in cards if tax_of(entry) == tax]
        if len(exact) == 1:
            return exact
        if exact:
            # Keep the ambiguity visible when the secondary key selects nobody.
            return [entry for entry in exact if same_name_city(entry, card)] or exact
    same = [entry for entry in cards if same_name_city(entry, card)]
    if not tax:
        return same
    if len(same) != 1 or (same[0].get("nip") or "").strip():
        return []
    prior = address(same[0])
    card = align_unit(card, prior)
    # Never fill a gap in the invoice from the directory in this fallback.
    if not all(card_key(k, prior[k]) and card_key(k, card[k]) for k in ADDRESS if k != "unit"):
        return []
    return same if all(card_key(k, prior[k]) == card_key(k, card[k]) for k in ADDRESS) else []


def compatible(entry,card):
    """Permit filling missing fields and separating a house number already in the street."""
    prior = address(entry)
    if not prior["house"] and prior["street"] == card["street"]+" "+card["house"]:
        prior["street"] = card["street"]
    if re.fullmatch(r"[0-9]{5}",prior["postalCode"]):
        prior["postalCode"] = prior["postalCode"][:2]+"-"+prior["postalCode"][2:]
    return all(not v or v==card[k] for k,v in prior.items())


def direction(firm, f):
    seller = nip(f["seller"])
    buyer = nip(f["buyer"]) if f.get("buyer") else ""
    require((seller == firm["nip"]) != (buyer == firm["nip"]), "foreign_firm")
    return ("sale", buyer) if seller == firm["nip"] else ("purchase", seller)


def usable(accounts):
    parents = {a.get("parent") for a in accounts}
    return {a["code"]: a for a in accounts if a["code"] not in parents and a.get("postingAllowed") is not False}


def received_on(issue):
    from calendar import monthrange
    issued=date.fromisoformat(issue)
    return issued.replace(day=monthrange(issued.year,issued.month)[1]).isoformat()


def automatic_choice(firm,snapshot,row):
    """Use the same posting and TXT preflight as the manual booking screen."""
    f=row["fields"]["fields"]
    route,tax=direction(firm,f)
    sale=route=="sale"
    prefix="buyer" if sale else "seller"
    card = invoice_card(f, prefix)
    matches = matching_cards(snapshot["cards"], tax, card)
    require(card["name"] or (tax and matches), "incomplete_card")
    require(len(matches)<=1,"directory_duplicate")
    choice=dict(confirmed=True,party=None,card=card,operation=f.get("operation") or f["issue"],
                payment="transfer",vatAccount="221-1" if sale else "221-2")
    if not sale:
        choice["received"]=received_on(f["issue"])
    if matches:
        entry=matches[0]
        require(tax or not entry.get("nip"), "card_conflict")
        prior=address(entry)
        if tax and tax_of(entry) == tax:
            # The invoice retains its printed data. Use the existing FK identity
            # as a whole instead of mixing two different addresses.
            printed = align_unit(card.copy(), prior)
            card.update(prior)
            if all(not prior[k] or card_key(k, prior[k]) == card_key(k, printed[k])
                   for k in ("street", "house", "unit", "postalCode", "city")):
                for k in ("street", "house", "unit", "postalCode", "city"):
                    if not card[k]:
                        card[k] = printed[k]
        else:
            card.update(align_unit(card, prior))
        for k,value in prior.items():
            if not tax and value:
                require(card[k],"incomplete_card")
            if card[k] and value and card_key(k, card[k]) == card_key(k, value):
                card[k]=value
            elif not card[k]:
                card[k]=value
        if re.fullmatch(r"[0-9]{5}",card["postalCode"]):
            card["postalCode"]=card["postalCode"][:2]+"-"+card["postalCode"][2:]
        choice["party"]=entry["id"]
        assigned=[r for r in snapshot["ids"] if r["contractor_id"]==entry["id"]]
        require(len(assigned)==1,"ambiguous_id")
        choice["txtId"]=str(assigned[0]["txt_id"])
    if not sale and not f.get("split"):
        choice["split"] = suggest(snapshot["accounts"], route, f, automatic=True)
    else:
        choice["split"] = suggest(snapshot["accounts"], route, f)
    return approval(firm,snapshot["accounts"],snapshot["cards"],row,choice)


def utility_charge(description, utility):
    """Match tariff components, excluding unrelated services on a bundled bill."""
    label = re.sub(r"^(?:ppe\s*)?[0-9]{10,24}\s+", "", description.casefold())
    if re.fullmatch(r"(?:opłata )?dystrybucyjna (?:stała|zmienna)|opłata handlowa(?: - e[- ]?faktura)?", label):
        return True
    if utility != "electric":
        return False
    return bool(re.fullmatch(
        r"opłata (?:oze|jakościowa|kogeneracyjna|abonamentowa|(?:stała|zmienna) sieciowa"
        r"|mocowa(?: [<>≤≥=]+ \d+ kwh)?)(?: (?:poza)?szczytowa| całodobowa)?", label))


def suggest(accounts, route, f, *, automatic=False):
    """Suggest a leaf for manual review or strict automatic preflight."""
    if f.get("split"):
        return deepcopy(f["split"])
    if route == "sale":
        code = "844-2" if f.get("kind") == "advance" else "702-2"
        require(code in usable(accounts), "missing_account")
    else:
        items = []
        categories = {}
        descriptions = [" ".join(r.get("description", "").split()) for r in f.get("items") or []]
        utilities = {k for pattern, k in reference.KEYWORDS if k in ("gas", "electric")
                     and any(re.search(pattern, desc, re.I) for desc in descriptions)}
        leaves = usable(accounts)
        bookkeeping = any(re.search(pattern, desc, re.I) for pattern, kind in reference.KEYWORDS
                          if kind == "books" for desc in descriptions)
        for item, description in zip(f.get("items") or [], descriptions):
            detected = {k for pattern, k in reference.KEYWORDS if re.search(pattern, description, re.I)}
            require(len(detected) <= 1, "ambiguous_account")
            category = next(iter(detected), item.get("category"))
            if (bookkeeping and not detected and category in ("services", "office", "other", "books")
                    and re.search(r"\b(?:usługi kadrowe|dokumentów kadrowych|obsługa kadrowa|"
                                  r"rozliczenie potrąceń komorniczych|zmiany w krs)\b", description, re.I)):
                category = "books"
            # A utility's distribution charges follow the sole explicitly named utility.
            if (not detected and len(utilities) == 1 and category in ("services", "energy", "other")
                    and utility_charge(description, next(iter(utilities)))):
                category = next(iter(utilities))
            items.append(dict(item,category=category))
            prefix,term = COST.get(category, ("",reference.TITLES.get(category)))
            if term and category not in categories:
                categories[category] = [code for code,a in leaves.items()
                    if not a.get("directory") and code.startswith(("3","4","5"))
                    and (code.startswith(prefix) if not prefix or prefix.endswith("-") else code == prefix)
                    and term in reference.title(a["name"]).replace("księgow", "ksiegow")]
        require(items, "missing_account")
        if automatic:
            resolved = []
            for item in items:
                options = categories.get(item["category"], [])
                require(options, "missing_account")
                require(len(options) == 1, "ambiguous_account")
                resolved.append(options[0])
            require(len(set(resolved)) == 1, "ambiguous_account")
        policy = dict(basis="net",categories=categories)
        code = rules._allocate(dict(f,items=items),policy,None)[0][0]
    return [dict(account=code,amount=f["net"])]


def resolve(cards, tax, choice):
    require(choice.get("confirmed") is True, "source_review")
    card = {k: (choice["card"].get(k) or "").strip() for k in ADDRESS}
    require(all(v for k,v in card.items() if k != "unit")
            and re.fullmatch(r"[0-9]{2}-[0-9]{3}",card["postalCode"]), "incomplete_card")
    name = fk_cards._name(card["name"])
    require(name, "incomplete_card")
    same = [c for c in cards if card_key("name", c["name"]) == card_key("name", card["name"])]
    matches = matching_cards(cards, tax, card)
    party = choice.get("party")
    if party:
        require(len(matches)==1, "directory_duplicate")
        entry = matches[0]
        require(entry["id"] == party and (tax or not entry.get("nip")) and compatible(entry,card)
                and (entry["active"] and not entry["test_only"]) and "needsReview" not in entry["address"]
                and (entry["address"].get("krajKod") or "PL").upper()=="PL", "card_conflict")
        pos = entry["fk_position"]
        require(pos is None or pos > 0, "directory_position")
    else:
        require(not same and not matches, "card_conflict")
        pos = None
    card.update(fk=pos,position=str(pos or ""),new=not pos)
    if tax:
        card["nip"] = tax
    else:
        # Temporary only for preflight. The server supplies the stable contractor UUID.
        card["personRef"] = party or str(uuid4())
    return card


def record(firm, accounts, cards, row, choice):
    data = row["fields"]
    require(data["checked"] is True and not data["decision"], "source_review")
    f = data["fields"]
    route,tax = direction(firm,f)
    sale = route=="sale"
    card = resolve(cards,tax,choice)
    if tax and choice.get("party"):
        printed = invoice_card(f, "buyer" if sale else "seller")
        candidates = matching_cards(cards, tax, printed)
        require(len(candidates) == 1 and candidates[0]["id"] == choice["party"], "card_conflict")
    dates = dict(issue=f["issue"])
    for key in ("operation",) + (() if sale else ("received",)):
        value = choice.get(key)
        if key == "operation" and not value:
            value = f.get("operation") or dates["issue"]
        require(value, "missing_"+key)
        try:
            require(date.fromisoformat(value).isoformat()==value, "date")
        except ValueError:
            raise ValueError("invalid_date") from None
        dates[key] = value
    # Required Symfonia fields use the operation date, independent of payment terms.
    dates["due"] = dates["operation"]
    # Supabase uses transfer as the posting mode. Keep the printed method in f.
    require(choice.get("payment")=="transfer", "payment")
    doc = dict(f,dates=dates,payment="transfer",digest=row["digest"])
    doc["tradeRead"] = any(k in f for k in gemini.TRADE)
    for role in ("seller","buyer"):
        doc[role] = dict(role=role,nip=f.get(role),country=f.get(role+"Country","" if doc["tradeRead"] else "PL").upper(),
                         vatId=f.get(role+"VatId",""))
    partner = doc["buyer" if sale else "seller"]
    partner.update({k:card[k] for k in ADDRESS})
    if not tax:
        partner.update(personName=card["name"],personRef=card["personRef"])
    base = "201-3-1" if sale else "202-3-1"
    leaves = usable(accounts)
    require(base in leaves and "kontrahen" in leaves[base].get("directory","").lower(), "settlement_account")
    vat = choice.get("vatAccount")
    if amount(f["vat"]):
        require(vat and vat.startswith("22"), "missing_account")
    split = choice.get("split")
    require(split and all(p["account"].startswith(("7","8") if sale else ("3","4","5"))
                          for p in split), "missing_account")
    policy = dict(settlement=base,vat=vat)
    # PDF plans mark leaves unknown. The operator confirms the account.
    year = str(firm["year"])
    plan = dict(firmId=firm["id"],nip=firm["nip"],year=year,
                accounts=[dict(a,postingAllowed=True) for a in leaves.values()])
    # Supabase enforces (firm, seller, year, normalized number) and digest uniqueness.
    proposal = rules.propose(plan,doc,year,plan,{route:policy},card,history=[],split=split)
    if proposal["issues"]:
        raise ValueError(proposal["issues"][0])
    if choice.get("txtId"):
        kid = choice["txtId"]
        require(re.fullmatch(r"[1-9][0-9]{4,10}",kid) and int(kid)>65535, "txt_id")
        card["txtId"] = kid
    return dict(direction=route,doc=doc,card=card,postings=proposal["postings"],policy=policy)


def approval(firm,accounts,cards,row,choice):
    require(not row["batch_id"], "issued")
    rec = record(firm,accounts,cards,row,choice)
    # Check encoding and the entire format before requesting a reservation.
    rec["card"].setdefault("txtId","65536")  # New cards get the actual ID atomically in approve_invoice.
    raw = txt_writer.render(firm,rec["direction"],[rec])
    txt_verify.verify(raw,firm,rec["direction"],[rec])
    card = {k:rec["card"][k] for k in ADDRESS}
    if rec["card"].get("nip"):
        card["nip"] = rec["card"]["nip"]
    return dict(choice,card=card,postings=rec["postings"])


def export(client,firm,snapshot,rows,folder,*,batch=None):
    """Stage verified bytes, compare revisions atomically, then publish. History can recover a lost response."""
    require(0 < len(rows) <= 500 and len({r["id"] for r in rows})==len(rows),"selection")
    manifest = [dict(id=r["id"],revision=r["revision"]) for r in rows]
    if batch:
        require(batch["manifest"] == manifest and batch["status"]=="issued" and not batch.get("results"),"stale")
    groups = {key:[] for key in FILES}
    ids = {x["contractor_id"]:str(x["txt_id"]) for x in snapshot["ids"]}
    for row in rows:
        a = row["approval"]
        require(row["company_id"]==firm["id"] and row["batch_id"]==(batch["id"] if batch else None)
                and a and a["revision"]==row["revision"],"stale")
        require(a["party"]==row["contractor_id"] and ids.get(a["party"])==a["txtId"], "txt_id")
        rec = record(firm,snapshot["accounts"],snapshot["cards"],row,a)
        require(rec["postings"]==a["postings"],"stale")
        groups[rec["direction"]].append(rec)
    selected = {r["id"] for r in rows}
    report = dict(test=False,nip=firm["nip"],year=firm["year"],documents=manifest,files={},
                  omitted=[dict(number=r["fields"]["fields"]["number"],status=state(r))
                           for r in snapshot["rows"] if r["id"] not in selected])
    with TemporaryDirectory(dir=folder) as temp:
        stage = Path(temp)/"verified"
        stage.mkdir()
        for route,records in groups.items():
            if records:
                path = stage/FILES[route]
                path.write_bytes(txt_writer.render(firm,route,records))
                raw = path.read_bytes()
                txt_verify.verify(raw,firm,route,records)
                report["files"][path.name] = sha256(raw).hexdigest()
        if batch and hasattr(client,"workspace_rpc"):
            require(client.workspace_rpc("profile",firm=firm["id"])["export"],"role")
        bid = batch["id"] if batch else client.issue(firm,manifest)
        report["id"] = str(UUID(bid))
        (stage/"batch.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf8")
        target = Path(folder)/("FK-"+report["id"])
        if target.exists() and batch:
            target = Path(folder)/("Kopia-"+report["id"]+"-"+uuid4().hex[:6])
        require(not target.exists(), "exists")
        stage.rename(target)
        return target