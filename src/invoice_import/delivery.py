"""Local AMS test batches. No FK connection. One journal per P4 workspace."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from PySide6.QtCore import QLockFile

from . import intake, txt_writer, txt_verify, fk_cards, rules
from .domain import nip, require
from .review import Review

FILES = {"purchase":"zakup.TXT","sale":"sprzedaz.TXT"}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False).encode()


def _root(session):
    root = session.work/"txt"
    require(root.resolve().parent==session.work.resolve() and not root.is_symlink(),"path")
    root.mkdir(exist_ok=True)
    return root


@contextmanager
def _lock(session):
    root=_root(session)
    lock=QLockFile(str(root/".p7.lock"))
    require(lock.tryLock(0),"busy")
    try:
        yield root
    finally:
        lock.unlock()


def history(session):
    batches=[]
    root=_root(session)
    for folder in sorted([*root.glob("TEST-P7-*"),*root.glob("TEST-P81-*")]):
        require(not folder.is_symlink() and folder.is_dir(),"path")
        meta=json.loads((folder/"batch.json").read_bytes())
        require(meta["id"]==folder.name and meta["nip"]==session.owner,"scope")
        for filename,digest in meta["files"].items():
            require((filename in FILES.values() or filename=="zaliczki.TXT" and folder.name.startswith("TEST-P7-"))
                    and sha256((folder/filename).read_bytes()).hexdigest()==digest,
                    "changed_txt")
        require({p.name for p in folder.iterdir() if p.suffix.lower()==".txt"}==set(meta["files"]),"files")
        result=folder/"result.json"
        if result.exists():
            outcome=json.loads(result.read_bytes())
            require(outcome["id"]==meta["id"] and set(outcome["documents"])==set(meta["documents"]),"result")
            states={r["state"] for r in outcome["documents"].values()}
            require(states=={"full":{"accepted"},"failed":{"rejected"},"partial":{"accepted","rejected"}}.get(
                outcome["status"]) and all(d["state"]=="accepted" or d["reason"].strip()
                                           for d in outcome["documents"].values()),"invalid_result")
            meta["result"]=outcome
        batches.append(meta)
    return sorted(batches,key=lambda x:x["created"])


def _identity(doc):
    return sha256(_json([nip(doc["seller"]["nip"]),doc["dates"]["issue"][:4],
                         " ".join(doc["number"].upper().split())])).hexdigest()


def _record(session,row):
    ctx=session.context
    doc=session.document(row)
    purchase=nip(doc["seller"]["nip"])!=session.owner
    direction="purchase" if purchase else "sale"
    policy=rules.policy_for(ctx["rules"],direction,doc["kind"])
    require(policy["settlement"]==("202-3-1" if purchase else "201-3-1"),"settlement_account")
    party=doc["seller" if purchase else "buyer"]
    tax=fk_cards.person_key(party) if "personRef" in party else nip(party["nip"])
    require(session.directory,"directory_missing")
    card=fk_cards.resolve(session.directory,session.owner,ctx["cards"][tax],session.external_ids)
    dates = dict(doc["dates"])
    dates["operation"] = dates.get("operation") or dates["issue"]
    dates["due"] = dates["operation"]
    doc["dates"] = dates
    for field in ("issue","operation","due","vatPeriod")+(("received",) if purchase else ()):
        value=dates.get(field)
        require(isinstance(value,str),"missing_"+field)
        iso=value+"-01" if field=="vatPeriod" else value
        require(date.fromisoformat(iso).isoformat()==iso,"date")
    doc = dict(doc, payment="transfer")  # Uniform settlement mode for TXT.
    require(dates["vatPeriod"]==dates["issue"][:7],"vat_period")
    from .validate import vat_rate
    require(all(vat_rate(g["rate"]) in ("23","8","5","0","ZW") for g in doc["vatGroups"]),"unsupported_vat")
    require(row["postings"] and not row["issues"] and row["status"]=="draft","review")
    return dict(doc=doc,direction=direction,policy=policy,card=card,postings=row["postings"])


def _sources(session):
    path=session.directory_path
    directory=fk_cards.load(path,session.owner) if path.is_file() else None
    ids=session.context.get("txtIds")
    if session.book_path and directory:
        ids=fk_cards.from_book(session.book_path,session.owner,directory)
    if ids and "next" in ids:
        require(nip(ids["nip"])==session.owner,"id_owner")
        ids=fk_cards.prepare_ids(ids,session.context["cards"],history(session))
    token=(directory["digest"] if directory else None,sha256(_json(ids)).hexdigest())
    return directory,ids,token


def candidates(session):
    """Rebuild from disk so an earlier screen cannot export a different revision."""
    require(not session.reference,"illustration")
    batch=json.loads((session.work/"batch.json").read_bytes())
    fresh=Review(session.work,batch,session.year,session.actor)
    require(fresh.scope==session.scope and fresh.context==session.context and
            fresh.events==session.events and fresh.rows==session.rows,"stale")
    fresh.directory,fresh.external_ids,token=_sources(session)
    require(session.directory_token in (None,token),"stale_directory")
    session.directory_token=token
    previous=history(session)
    available,report={},[]
    seen=set()
    for i,row in enumerate(fresh.rows):
        line=dict(index=i+1,name=row["name"],pages=row["pages"],number=row["fields"].get("number"),
                  status=row["status"],issues=list(row["issues"]),reason=row["reason"])
        report.append(line)
        if row["status"]!="draft":
            continue
        try:
            fresh.data(i)
            record=_record(fresh,row)
            key=_identity(record["doc"])
            require(key not in seen and row["digest"] not in seen,"duplicate")
            seen.update((key,row["digest"]))
            for meta in previous:
                for prior,item in meta["documents"].items():
                    if prior==key or item["digest"]==row["digest"]:
                        result=meta.get("result",{}).get("documents",{}).get(prior,{})
                        require(result.get("state")=="rejected",result.get("state","unknown"))
            name=fresh.context.get("plan",{}).get("company") or fresh.context.get("name")
            require(name,"company")
            # A field outside CP1250 must not prevent issuing other eligible documents.
            owner=dict(nip=fresh.owner,name=name)
            raw=txt_writer.render(deepcopy(owner),record["direction"],[deepcopy(record)])
            txt_verify.verify(raw,owner,record["direction"],[record])
            line.update(status="ready",direction=record["direction"])
            available[i]=(key,record)
        except (ValueError,TypeError,KeyError,OSError) as exc:
            issue="encoding" if isinstance(exc,UnicodeError) else str(exc) if isinstance(exc,ValueError) else "metadata"
            line.update(status="blocked",issues=[issue])
    return available,report


def create(session,selected):
    with _lock(session) as root:
        available,report=candidates(session)
        require(selected and len(set(selected))==len(selected) and set(selected)<=set(available),"selection")
        owner=dict(nip=session.owner,name=session.context["plan"].get("company") or session.context["name"])
        batch_id="TEST-P81-"+uuid4().hex
        documents,files,groups={},{},{}
        ids,taxes={},{}
        for i in sorted(selected):
            key,rec=available[i]
            card=rec["card"]
            party_key=fk_cards.person_key(card) if "personRef" in card else nip(card["nip"])
            require(ids.setdefault(card["txtId"],card)==card and
                    taxes.setdefault(party_key,card["txtId"])==card["txtId"],"card_conflict")
            groups.setdefault(rec["direction"],[]).append(rec)
            documents[key]=dict(partyKey=party_key,index=i+1,digest=rec["doc"]["digest"],number=rec["doc"]["number"],
                                direction=rec["direction"],fk=card["position"],txtId=card["txtId"],kind=rec["doc"]["kind"])
            report[i]["status"]="included"
        for line in report:
            if line["status"]=="ready":
                line["status"]="not_selected"
        with TemporaryDirectory(dir=root,prefix=".pending-") as tmp:
            stage=Path(tmp)/"checked"
            stage.mkdir()
            for direction,records in groups.items():
                filename=FILES[direction]
                path=stage/filename
                path.write_bytes(txt_writer.render(deepcopy(owner),direction,deepcopy(records)))
                raw=path.read_bytes()
                txt_verify.verify(raw,owner,direction,records)
                files[filename]=sha256(raw).hexdigest()
            meta=dict(id=batch_id,nip=session.owner,year=session.year,company=owner["name"],
                      created=_now(),actor=session.actor,documents=documents,files=files,report=report,
                      testOnly=True,directoryHash=session.directory_token[0])
            require(json.loads((session.work/"accounting.json").read_bytes())==session.context,"stale")
            if session.path.exists():
                require(json.loads(session.path.read_bytes())["events"]==session.events,"stale")
            for i in selected:
                session.data(i)
            require(_sources(session)[2]==session.directory_token,"stale_directory")
            (stage/"batch.json").write_bytes(_json(meta))
            stage.rename(root/batch_id)
        return root/batch_id


def confirm(session,batch_id,decisions):
    """Unknown stays pending. Explicit results are final for this attempt."""
    with _lock(session) as root:
        batch=next((m for m in history(session) if m["id"]==batch_id),None)
        require(batch and batch["year"]==session.year and "result" not in batch,"closed")
        require(set(decisions)==set(batch["documents"]),"incomplete")
        outcomes={}
        for key,(state,reason) in decisions.items():
            require(state in ("accepted","rejected"),"unknown")
            require(isinstance(reason,str) and (state=="accepted" or reason.strip()),"reason")
            outcomes[key]=dict(state=state,reason=reason.strip())
        states={row["state"] for row in outcomes.values()}
        status="partial" if len(states)>1 else "full" if "accepted" in states else "failed"
        result=dict(id=batch_id,status=status,documents=outcomes,actor=session.actor,confirmed=_now())
        intake._write(root/batch_id/"result.json",_json(result))
        return status
