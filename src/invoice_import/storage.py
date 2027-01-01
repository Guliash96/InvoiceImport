"""Managed files live below the chosen root. Never replace a source or a published PDF."""
from datetime import datetime, date
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import uuid4

from PySide6.QtCore import QLockFile

from .domain import require
from . import intake

FOLDERS = {"sale":"Sprzedaż", "purchase":"Zakup", "advance":"Faktury zaliczkowe",
           "correction":"Faktury korygujące", "proforma":"Proformy", "duplicate":"Duplikaty",
           "review":"Do weryfikacji", "txt":"Pliki do importu","original":"Oryginały",
           "statement":"Wyciągi"}
MARKER = ".invoiceimport"


def clean(text):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]',"_",text)[:42].strip(". ") or "Firma"


def directory(path):
    path.mkdir(exist_ok=True,parents=True)
    return path


def initialize(path):
    require(str(path).strip(),"folder")
    root = directory(Path(path).resolve())
    with NamedTemporaryFile(dir=root):
        pass
    (root/MARKER).touch(exist_ok=True)
    return root


def folder(root,firm):
    return root/(clean(firm["name"])+" - "+firm["nip"])/str(firm["year"])


def month(root,firm,fields):
    try:
        issued = date.fromisoformat(fields.get("issue",""))
        if issued.year==int(firm["year"]):
            return folder(root,firm)/f"{issued.month:02}"
    except (ValueError,TypeError):
        pass
    return folder(root,firm)/"Bez daty"


def publish(path,data):
    directory(path.parent)
    digest = sha256(data).hexdigest()
    if not path.exists():
        with NamedTemporaryFile(dir=path.parent,delete=False) as tmp:
            tmp.write(data)
        tmp = Path(tmp.name)
        try:
            # Windows rename is exclusive, including on an SMB share.
            tmp.rename(path)
        except FileExistsError:
            tmp.unlink()
    require(sha256(path.read_bytes()).hexdigest()==digest,"changed")
    return path


def save_json(path,value):
    directory(path.parent)
    intake._write(path,json.dumps(value,ensure_ascii=False).encode("utf-8"))


def csv_history(root,firm,add=None):
    base = folder(root,firm)/".Dane"/"Symfonia"
    if add:
        stamp = datetime.now().isoformat(timespec="seconds")
        save_json(base/(uuid4().hex+".json"),dict(at=stamp,keys=sorted(add)))
    keys,last = set(),""
    for path in base.glob("*.json"):
        item = json.loads(path.read_bytes())
        last = max(last,item["at"])
        keys.update(map(tuple,item["keys"]))
    return keys,last[:10]


def runs(root,firm):
    return folder(root,firm)/".Dane"/"Sesje"


def begin(root,firm,paths,starts,internal=False):
    for p in paths:
        require(p.is_file() and not p.is_symlink() and p.suffix.lower()==".pdf"
                and p.stat().st_size<=32*1024**2,"selection")
        if not internal:
            require(not any((d/MARKER).exists() for d in p.resolve().parents),"managed")
    require(len({p.name.lower() for p in paths})==len(paths),"selection")
    work = directory(runs(root,firm)/(datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid4().hex[:8]))
    save_json(work/"input.json",dict(files=[str(p.resolve()) for p in paths],starts=starts))
    return work


def originals(work,progress=None):
    state = json.loads((work/"input.json").read_bytes())
    copies=[]
    for i,source in enumerate(state["files"],1):
        p = Path(source)
        dest = work/"Oryginały"/p.name
        if not dest.exists():
            if progress:
                progress(f"PDF   {i}/{len(state['files'])}    {p.name}")
            require(p.stat().st_size<=32*1024**2,"selection")
            publish(dest,p.read_bytes())
        copies.append(dest)
    return copies,state["starts"]


def attach(session,firm,root,lock):
    session.firm,session.root,session.lock = firm,root,lock
    session.prior = []
    for p in runs(root,firm).glob("*/index.json"):
        if p.parent!=session.work.parent:
            session.prior.extend(json.loads(p.read_bytes()))
    session.ledger = session.work/"recognition.sqlite"


def managed_session(work):
    lock = QLockFile(str(work/"session.lock"))
    lock.setStaleLockTime(0)
    require(lock.tryLock(0),"busy")
    return lock


def foreign(fields,owner):
    from .domain import nip
    try:
        sides = {nip(fields.get(k)) for k in ("buyer","seller")}
        return len(sides)==2 and owner not in sides
    except (ValueError,TypeError):
        return False


def organize(session,only=None):
    if not hasattr(session,"root"):
        return
    root,firm = session.root,session.firm
    index = getattr(session,"file_index",{})
    session.file_index=index
    copied=set()
    for i,r in enumerate(session.rows):
        if only is not None and i!=only:
            continue
        index.pop(i,None)
        if not r["output"]:
            continue
        f = r["fields"]
        state = session.matches.get(i)
        kind = f.get("kind")
        digest = r["digest"]
        dest = month(root,firm,f)
        if "foreign_firm" in r["source"] or foreign(f,firm["nip"]):
            target = root/"Inne firmy"
        elif state in ("symfonia_match","duplicate_candidate","registered","file_created","local_match","version_conflict") or r["decision"]=="duplicate":
            target = dest/FOLDERS["duplicate"]
        elif kind=="proforma":
            target = dest/FOLDERS[kind]
        elif firm["nip"] not in (f.get("seller"),f.get("buyer")):
            target = root/"Nierozpoznane"
        elif kind in ("advance","correction","statement"):
            target = dest/FOLDERS[kind]
        elif kind=="invoice" and f.get("number") and f.get("issue") and not r["decision"]:
            target = dest/FOLDERS["sale" if f.get("seller")==firm["nip"] else "purchase"]
        else:
            target = dest/FOLDERS["review"]
        data = session.data(i)
        path = publish(target/(clean(f.get("number","") or "PDF")+"-"+digest[:16]+".pdf"),data)
        if kind!="proforma" and target!=root/"Inne firmy":
            index[i]=dict(digest=digest,path=path.relative_to(root).as_posix(),seller_nip=f.get("seller"),
                              issued=f.get("issue"),number=f.get("number"),ksef=f.get("ksef"))
        original = session.work.parent/"Oryginały"/r["name"]
        orig = target if target.parent==root else dest
        if (orig,original) not in copied and original.is_file():
            copied.add((orig,original))
            key = session.scope["sources"][r["name"]]
            raw = original.read_bytes()
            require(sha256(raw).hexdigest()==key,"changed")
            publish(orig/"Oryginały"/(clean(original.stem)+"-"+key[:12]+".pdf"),raw)
    save_json(session.work.parent/"index.json",list(index.values()))


def lookup(root,firm,digest):
    for path in runs(root,firm).glob("*/index.json"):
        for record in json.loads(path.read_bytes()):
            if record["digest"]==digest:
                link = (root/record["path"]).resolve()
                if link.is_relative_to(root) and link.is_file():
                    return link


def exports(root,firm,rows):
    months = {month(root,firm,r["fields"]["fields"]) for r in rows}
    return directory((months.pop() if len(months)==1 else folder(root,firm)/"Różne miesiące")/FOLDERS["txt"])

DUPLICATES = {"duplicate_candidate","registered","file_created","symfonia_match","local_match","duplicate"}


def alert_reason(session,i):
    row=session.rows[i]
    kind=row["fields"].get("kind","")
    state=session.matches.get(i)
    if state=="foreign_firm" or foreign(row["fields"],session.owner):
        return "foreign_firm"
    if i in getattr(session,"ready",{}):
        return ""
    if row.get("decision")=="duplicate" or row["fields"].get("duplicateMark"):
        return "duplicate_candidate"
    if state in DUPLICATES:
        if state in ("file_created","registered") and (row.get("sync") or {}).get("revision"):
            return getattr(session,"booking_errors",{}).get(i,"")
        return state
    if row.get("decision"):
        return row["decision"]
    if state in ("outside_year","proforma") or kind in ("statement","proforma","correction"):
        return state if state=="outside_year" else kind
    if state=="version_conflict" or "version_conflict" in getattr(session,"check_errors",{}).get(i,[]):
        return "version_conflict"
    if row.get("checked"):
        return getattr(session,"booking_errors",{}).get(i,"" if (row.get("sync") or {}).get("revision") else "local_only")
    reasons=getattr(session,"check_errors",{}).get(i) or row["fields"].get("ocrReview")
    if reasons:
        return reasons[0]
    return next((s for s in row.get("source",[]) if s in ("pagination","unsupported_kind","multiple_documents")), "review")


def needs_review(session,i):
    """Only real problems stay in the review list: not stored, foreign or pro forma documents."""
    reason=alert_reason(session,i)
    return bool(reason) and reason not in DUPLICATES|{"foreign_firm","proforma","statement"}


def save_alerts(session):
    if not getattr(session,"root",None) or not session.scope.get("selected"):
        return
    alerts=[]
    for i,row in enumerate(session.rows):
        reason=alert_reason(session,i)
        if reason:
            alerts.append(dict(reason=reason,name=row["name"],number=row["fields"].get("number",""),
                               pages=row["pages"],digest=row["digest"],output=row["output"]))
    save_json(session.work.parent/"alerts.json",alerts)


def alerts(root,firm):
    if not root:
        return
    base=runs(root,firm).resolve()
    for path in sorted(base.glob("*/alerts.json"),reverse=True):
        if not path.resolve().is_relative_to(base):
            continue
        try:
            rows=json.loads(path.read_bytes())
            work=(path.parent/"Podział").resolve()
            for item in rows:
                link=(work/item["output"]).resolve() if item["output"] else None
                if link and (not link.is_relative_to(work) or not work.is_relative_to(base)):
                    continue
                yield dict(item,path=link,session=path.parent.name)
        except (ValueError,TypeError,KeyError,OSError):
            continue
