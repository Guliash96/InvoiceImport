"""Check explicitly selected PDFs against the active company's shared register."""
import csv
from pathlib import Path
from tempfile import mkdtemp
from . import intake,storage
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


def recognize(session,indices,progress=None):
    done = 0
    for i in indices:
        row = session.rows[i]
        if session.matches[i] not in ("draft","review") or row["checked"] or row["decision"]:
            continue
        if progress:
            progress(f"Gemini + OCR   {done+1}/{len(indices)}    "+row["name"])
        try:
            result = session.recognize(i)
        except (ValueError,RuntimeError,OSError) as exc:
            return done,str(exc) if isinstance(exc,ValueError) else "no_pdf"
        if not result.get("fields") or (result["status"]!="ok" and not result.get("issueCheck")):
            return done,result["status"]
        fields = merge(row,result)
        session.update(i,fields,"recognize",checked=False)
        session.matches = match_rows(session,session.register)
        storage.organize(session,i)
        record(session,i,"recognized")
        done += 1
    return done,"ok"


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
    from .validate import reconcile
    try:
        reconcile(f)
    except (ValueError,TypeError,KeyError):
        f.setdefault("ocrReview",[]).extend(["net","vat","gross","items","vatGroups"])
    return f
