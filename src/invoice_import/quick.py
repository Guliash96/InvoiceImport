"""Check explicitly selected PDFs against the active company's shared register."""
import csv
from datetime import date
from pathlib import Path
import re
from tempfile import mkdtemp
from . import gemini, intake, storage
from .domain import nip, require
from .review import Review


def identity(fields):
    try:
        number = " ".join(fields["number"].upper().split())
        if number and fields["issue"]:
            return nip(fields["seller"]),fields["issue"][:4],number
    except (ValueError, KeyError, TypeError, AttributeError):
        pass


def read_history(path,company):
    """Local normalized CSV of posted and buffered documents for one company/year."""
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1250")
    rows = csv.reader(text.splitlines(),delimiter=";",strict=True)
    names = [name.strip().lower() for name in next(rows,[])]
    required = ("nip firmy","nip sprzedawcy","numer faktury","data wystawienia")
    require(all(names.count(k)==1 for k in required),"columns")
    keys = set()
    for row in rows:
        if not row:
            continue
        require(len(row)==len(names),"columns")
        owner,seller,number,issued = (row[names.index(k)] for k in required)
        key = identity(dict(seller=seller,number=number,issue=intake.issue_iso(issued)))
        require(nip(owner)==company["nip"] and key and key[1]==str(company["year"]),"scope")
        keys.add(key)
    require(keys,"empty")
    return keys


def compare(session,client,company):
    session.register = client.scoped(company,"invoices","digest,seller_nip,issued,number,batch_id,ksef:fields->fields->>ksef")
    return match_rows(session,session.register)


def match_rows(session,known):
    by_hash = {r["digest"]:r for r in known}
    keys = {identity(dict(seller=r["seller_nip"],issue=r["issued"],number=r["number"])) for r in known}
    codes = {r.get("ksef","").upper() for r in known if r.get("ksef")}
    prior = getattr(session,"prior",[])
    hashes = {r["digest"] for r in prior}
    local_keys = {identity(dict(seller=r["seller_nip"],issue=r["issued"],number=r["number"])) for r in prior}
    local_codes = {r["ksef"].upper() for r in prior if r.get("ksef")}
    seen = set()
    result = {}
    for i,r in enumerate(session.rows):
        f = r["fields"]
        key = identity(f)
        code = f.get("ksef","").upper()
        if "foreign_firm" in r["source"] or storage.foreign(f,session.owner):
            result[i] = "foreign_firm"
        elif f.get("kind")=="proforma":
            result[i] = "proforma"
        elif not r["output"]:
            result[i] = "no_pdf"
        elif key in getattr(session,"history_keys",()):
            result[i] = "symfonia_match"
        elif r["digest"] in by_hash:
            result[i] = "file_created" if by_hash[r["digest"]]["batch_id"] else "registered"
        elif (key and key in keys) or r["digest"] in seen or code in codes:
            result[i] = "duplicate_candidate"
        elif r["digest"] in hashes or (key and key in local_keys) or code in local_codes:
            result[i] = "local_match"
        elif f.get("issue") and not f["issue"].startswith(session.year+"-"):
            result[i] = "outside_year"
        elif f.get("kind") not in ("invoice","advance") or r["source"] or r["checked"] or r["decision"]:
            result[i] = "review"
        else:
            result[i] = "draft"
        if f.get("kind") in ("invoice","advance"):
            seen.add(r["digest"])
            if code:
                codes.add(code)
            if key:
                keys.add(key)
    return result


def prepare(paths,client,company,actor,*,starts=None,root=None,history=(),resume=None,internal=False,progress=None):
    paths = [Path(p) for p in paths]
    require(paths or resume,"selection")
    if root is None:
        raise ValueError("folder")
    home = resume or storage.begin(root,company,paths,starts,internal)
    lock = storage.managed_session(home)
    paths,starts = storage.originals(home,progress)
    work = home/"Podział"
    batch = intake.scan_folder(paths[0].parent,work,company["nip"],selected=paths,starts=starts,
                               progress=lambda name,n:progress(f"PDF / OCR   {name}   ·   {n}") if progress else None)
    session = Review(work,batch,str(company["year"]),actor)
    storage.attach(session,company,root,lock)
    session.history_keys = history
    session.reference = client.sources(company)
    session.refresh()
    session.matches = compare(session,client,company)
    storage.organize(session)
    session.remote=client,company
    client.workspace_rpc()
    events=[]
    for i,r in enumerate(session.rows):
        if r.get("digest") and session.matches[i]!="foreign_firm":
            events.append(metric(session,i,"intake"))
            if session.matches[i] in ("duplicate_candidate","symfonia_match","local_match"):
                events.append(metric(session,i,"duplicate"))
    if events:
        client.events(company,events)
    return session


def metric(session,i,action):
    row=session.rows[i]
    return dict(action=action,digest=row["digest"],source=session.scope["sources"][row["name"]],
                pages=len(row["pages"]),kind=row["fields"].get("kind") or "other",direction=row.get("direction") or "")


def record(session,i,action):
    client,company=session.remote
    client.events(company,[metric(session,i,action)])


def _preview_matches(session, i, fields):
    previous = session.rows[i]["fields"]
    session.rows[i]["fields"] = fields
    try:
        return match_rows(session, session.register)
    finally:
        session.rows[i]["fields"] = previous


def can_auto_accept(session, i, fields, *, issue_check=None, matches=None):
    """Quiet checks: accept automatically only when OCR, Gemini, math, NIP, firm and duplicates all pass."""
    row = session.rows[i]
    if not row.get("output") or not row.get("digest"):
        return False, ["no_pdf"]
    if fields.get("kind") not in ("invoice", "advance"):
        return False, ["unsupported_kind"]
    if "foreign_firm" in row.get("source", ()) or storage.foreign(fields, session.owner):
        return False, ["foreign_firm"]
    reasons = []
    if issue_check is not None and not issue_check.get("confirmed"):
        reasons.append("issue")
    if fields.get("ocrReview"):
        reasons.extend(fields["ocrReview"])
    if not (fields.get("number") or "").strip():
        reasons.append("missing_number")
    issued = (fields.get("issue") or "").strip()
    if not issued:
        reasons.append("missing_date")
    elif issued[:4] != session.year:
        reasons.append("outside_year")
    else:
        try:
            require(date.fromisoformat(issued).isoformat() == issued)
        except ValueError:
            reasons.append("invalid_date")
    ksef = (fields.get("ksef") or "").strip().upper()
    if ksef and not re.fullmatch(r"[A-Z0-9]{10}-[0-9]{8}-[A-Z0-9]{12}-[A-Z0-9]{2}", ksef):
        reasons.append("ksef")
    try:
        seller = nip(fields.get("seller"))
    except ValueError:
        seller = ""
        reasons.append("invalid_seller")
    buyer_raw = (fields.get("buyer") or "").strip()
    buyer = ""
    person_buyer = False
    if buyer_raw:
        try:
            buyer = nip(buyer_raw)
        except ValueError:
            reasons.append("invalid_buyer")
    elif seller == session.owner and (fields.get("buyerName") or "").strip():
        person_buyer = True
    if seller and session.owner not in (seller, buyer):
        reasons.append("foreign_firm" if buyer else "party")
    elif seller and buyer and seller == buyer:
        reasons.append("party")
    elif not buyer and not person_buyer:
        reasons.append("party")
    direction = "sale" if seller == session.owner else "purchase" if buyer == session.owner else None
    from .validate import reconcile
    try:
        reconcile(fields)
    except (ValueError, TypeError, KeyError):
        reasons.append("amounts")
    if direction:
        from . import trade
        doc = dict(fields, dates={"issue": issued}, tradeRead=any(k in fields for k in gemini.TRADE))
        for role in ("seller", "buyer"):
            doc[role] = dict(
                role=role,
                nip=fields.get(role),
                country=(fields.get(role + "Country") or "").upper(),
                vatId=fields.get(role + "VatId") or "",
            )
            if role == "buyer" and person_buyer:
                doc[role]["personName"] = fields.get("buyerName", "")
        flags = trade.signals(doc, direction)
        if flags:
            reasons.extend(flags)
    current_matches = session.matches if matches is None else matches
    match = current_matches.get(i)
    if match in ("duplicate_candidate", "symfonia_match", "registered", "file_created", "foreign_firm", "proforma", "outside_year"):
        reasons.append(match)
    reasons = list(dict.fromkeys(reasons))
    return not reasons, reasons


def recognize(session, indices, progress=None, *, auto_sync=False):
    done = 0
    stats = dict(saved=0, anomalies=0, foreign=0, conflict=0)
    for i in indices:
        row = session.rows[i]
        if session.matches[i] not in ("draft", "review", "local_match") or row["checked"] or row["decision"]:
            continue
        if progress:
            progress(f"Gemini + OCR   {done+1}/{len(indices)}    "+row["name"])
        try:
            result = session.recognize(i)
        except (ValueError, RuntimeError, OSError) as exc:
            session.last_run = stats
            return done, str(exc) if isinstance(exc, ValueError) else "no_pdf"
        if not result.get("fields") or (result["status"] != "ok" and not result.get("issueCheck")):
            session.last_run = stats
            return done, result["status"]
        fields = merge(row, result)
        accepted = False
        anomalies = []
        if auto_sync:
            preview = _preview_matches(session, i, fields)
            accepted, anomalies = can_auto_accept(
                session, i, fields, issue_check=result.get("issueCheck"), matches=preview
            )
        firm_id = session.remote[1]["id"] if accepted and hasattr(session, "remote") else None
        session.update(i, fields, "recognize", checked=accepted, firm=firm_id)
        session.matches = match_rows(session, session.register)
        storage.organize(session, i)
        record(session, i, "recognized")
        if auto_sync:
            if accepted and hasattr(session, "remote"):
                from .sync import synchronize
                counts = synchronize(session, *session.remote, only=i)
                session.matches = match_rows(session, session.register)
                if counts["saved"]:
                    stats["saved"] += 1
                elif counts["conflict"]:
                    stats["conflict"] += 1
                else:
                    stats["anomalies"] += 1
            elif "foreign_firm" in anomalies:
                stats["foreign"] += 1
            else:
                stats["anomalies"] += 1
        done += 1
    session.last_run = stats
    return done, "ok"


def merge(row,result):
    f = dict(result["fields"])
    prior = row["fields"]
    if not f.get("kind"):
        f["kind"]=prior.get("kind","other")
    if prior.get("kind") in ("correction","proforma","advance") and prior["kind"]!=f["kind"]:
        f["kind"]=prior["kind"]
        f.setdefault("ocrReview",[]).append("kind")
    if prior.get("ksef"):
        if f.get("ksef") and prior["ksef"]!=f["ksef"].upper():
            f.setdefault("ocrReview",[]).append("ksef")
        f["ksef"]=prior["ksef"]
    for key in ("items", "vatGroups"):
        for item in f.get(key) or []:
            if isinstance(item.get("rate"), str):
                item["rate"] = item["rate"].strip().removesuffix("%").strip()
    from .validate import reconcile
    try:
        reconcile(f)
    except (ValueError,TypeError,KeyError):
        f.setdefault("ocrReview",[]).extend(["net","vat","gross","items","vatGroups"])
    return f
