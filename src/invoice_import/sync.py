"""Optimistic folder synchronization. Only explicit cloud edits may be retried."""
from datetime import datetime, timezone

from . import storage
from .cloud import Client
from .domain import require
from .quick import identity

KEYS = ("fields","decision","reason","checked")


def local_reason(session, firm, i):
    row = session.rows[i]
    f = row["fields"]
    if "foreign_firm" in row.get("source", ()) or storage.foreign(f, firm["nip"]):
        return "foreign_firm"
    if not row.get("digest") or not row.get("output"):
        return "no_pdf"
    if f.get("kind") == "proforma":
        return "proforma"
    if identity(f) in getattr(session, "history_keys", ()):
        return "symfonia_match"
    if f.get("issue") and f["issue"][:4] != str(firm["year"]):
        return "outside_year"
    if not row.get("checked"):
        return "not_checked"
    try:
        Client.payload(firm, row)
    except (ValueError, TypeError) as exc:
        code = str(exc)
        return code if code in ("company", "ksef", "local_only") else "fields"
    return "local_only"


def synchronize(session,client,firm,*,only=None,discard=False):
    require(session.owner==firm["nip"] and session.year==str(firm["year"]), "foreign_firm")
    edited = {e["index"] for e in session.events}
    rows,events = session.rows.copy(),session.events.copy()
    counts = dict(saved=0,loaded=0,conflict=0,local=0)
    if only is None:
        known = {r["digest"]:r for r in client.scoped(firm,"invoices","digest,revision,batch_id")}
    for i,old in enumerate(rows):
        if only is not None and only!=i:
            continue
        digest = old["digest"]
        if ("foreign_firm" in old.get("source",()) or not digest or not old["output"]
                or old["fields"].get("kind")=="proforma"
                or identity(old["fields"]) in getattr(session,"history_keys",())):
            counts["local"]+=1
            continue
        sync = old.get("sync") or {}
        if sync.get("firm")!=firm["id"]:
            sync = {}
        if session.scope.get("selected") and not discard:
            if not old["checked"] or not sync or (only is None and sync.get("dirty")):
                counts["local"]+=1
                continue
        rev = sync.get("revision",0)
        if only is None and sync and not sync["dirty"] and known.get(digest,{}).get("revision")==rev:
            continue
        session.data(i)
        remote = client.invoice(firm,digest) if only is not None or digest in known else None
        new = dict(old)
        try:
            local = Client.payload(firm,old)
        except (ValueError,TypeError):
            local = None
        if remote and local==remote["fields"]:
            rev = remote["revision"]
        elif remote and (discard or (not sync.get("dirty") and (sync or i not in edited))):
            data = remote["fields"]
            require(isinstance(data["fields"],dict) and data["decision"] in ("","defer","duplicate","exclude"),"fields")
            new.update({k:data[k] for k in KEYS})
            rev = remote["revision"]
            events.append(dict(actor=session.actor,time=datetime.now(timezone.utc).isoformat(),
                               index=i,action="sync",before={k:old[k] for k in KEYS},after=data))
            counts["loaded"]+=1
        elif discard:
            raise ValueError("missing")
        elif (remote and remote["revision"]!=rev) or (not remote and rev):
            counts["conflict"]+=1
            continue
        elif not local or (not sync and i in edited and only is None):
            counts["local"]+=1
            continue
        else:
            try:
                rev = client.save_invoice(firm,old,rev)["revision"]
            except ValueError as exc:
                if str(exc) not in ("duplicate","stale","request"):
                    raise
                counts["conflict" if str(exc)!="request" else "local"]+=1
                continue
            counts["saved"]+=1
        new["sync"] = dict(firm=firm["id"],revision=rev,dirty=False)
        rows[i] = new
    if rows!=session.rows:
        session.persist(rows,events)
    return counts
