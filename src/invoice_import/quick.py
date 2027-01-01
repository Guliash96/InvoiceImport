"""Check explicitly selected PDFs against the active company's shared register."""
import csv
from datetime import date
from pathlib import Path
import re
from tempfile import mkdtemp
from . import gemini, intake, storage, segment
from .domain import identifier, ksef_key, nip, require
from .review import Review
from .validate import amount


def identity(fields):
    try:
        number = identifier(fields["number"]).upper()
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
    session.register = client.scoped(company,"invoices","digest,seller_nip,issued,number,batch_id,ksef:fields->fields->>ksef,gross:fields->fields->>gross")
    return match_rows(session,session.register)


def match_rows(session,known):
    by_hash = {r["digest"]:r for r in known}
    keys = {identity(dict(seller=r["seller_nip"],issue=r["issued"],number=r["number"])) for r in known}
    by_key = {identity(dict(seller=r["seller_nip"],issue=r["issued"],number=r["number"])):r for r in known}
    codes = {ksef_key(r.get("ksef")) for r in known if r.get("ksef")}
    seen = set()
    result = {}
    for i,r in enumerate(session.rows):
        f = r["fields"]
        key = identity(f)
        code = ksef_key(f.get("ksef"))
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
        elif key and key in by_key and by_key[key].get("gross"):
            # Same invoice from another file: the database is the authority.
            try:
                same = (by_key[key]["issued"] == f.get("issue")
                        and amount(by_key[key]["gross"]) == amount(f.get("gross")))
            except ValueError:
                same = False
            result[i] = ("file_created" if by_key[key]["batch_id"] else "registered") if same else "version_conflict"
        elif (key and key in keys) or r["digest"] in seen or code in codes:
            result[i] = "duplicate_candidate"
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


def prepare(paths,client,company,actor,*,starts=None,root=None,history=(),resume=None,internal=False,progress=None,segment_pdf=False):
    paths = [Path(p) for p in paths]
    require(paths or resume,"selection")
    if root is None:
        raise ValueError("folder")
    home = resume or storage.begin(root,company,paths,starts,internal)
    lock = storage.managed_session(home)
    paths,starts = storage.originals(home,progress)
    starts,hints=segment.plan(home,paths,starts,client,company,segment_pdf,progress)
    work = home/"Podział"
    batch = intake.scan_folder(paths[0].parent,work,company["nip"],selected=paths,starts=starts,
                               progress=lambda name,n:progress(f"PDF / OCR   {name}   ·   {n}") if progress else None)
    session = Review(work,batch,str(company["year"]),actor)
    for row in session.rows:
        # Bank statements are not invoices and are never sent to recognition.
        if row["name"].casefold().startswith(("wyciag","wyciąg")):
            row["fields"]["kind"]="statement"
    for row in session.rows:
        if row["pages"]:
            name=row["name"]
            pages=batch["files"][name]["pages"]
            segment.confirm(row,hints.get((name,row["pages"][0])),[pages[j-1] for j in row["pages"]])
    storage.attach(session,company,root,lock)
    session.history_keys = set(history)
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
    storage.save_alerts(session)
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
    source = set(row.get("source", ()))
    issued_date = fields.get("issue")
    if (issue_check and issue_check.get("confirmed") and not issue_check.get("ocrOnly")
            and not issue_check.get("ambiguous") and issue_check.get("local") == [issued_date]):
        try:
            if intake.issue_iso(issue_check.get("model") or "") == issued_date:
                source.discard("conflict_issue")
        except ValueError:
            pass
    if source & {"conflict_ksef", "multiple_ksef"}:
        reasons.append("ksef")
    if source & {"multiple_documents","pagination","conflict_number","crop","unsupported_kind","conflict_seller","conflict_buyer","conflict_issue"}:
        reasons.append("pagination")
    if not issue_check or not issue_check.get("confirmed"):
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
    ksef = ksef_key(fields.get("ksef"))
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
    if match in ("duplicate_candidate", "local_match", "symfonia_match", "registered", "file_created", "version_conflict", "foreign_firm", "proforma", "outside_year"):
        reasons.append(match)
    reasons = list(dict.fromkeys(reasons))
    return not reasons, reasons


def approve_saved(session,indices):
    """Only approve exact revisions newly synced by this recognition pass."""
    from . import shared
    from .cloud import Client
    client,firm=session.remote
    session.ready=getattr(session,"ready",{})
    session.booking_errors=getattr(session,"booking_errors",{})
    if not indices:
        return
    if not client.profile.get("approve"):
        session.booking_errors.update(dict.fromkeys(indices,"role"))
        return
    snapshot=client.workspace(firm)
    remote={r["digest"]:r for r in snapshot["rows"]}
    rows=session.rows.copy()
    for i in indices:
        local=rows[i]
        try:
            row=remote.get((local.get("sync") or {}).get("digest") or local["digest"])
            sync=local["sync"]
            require(row and row["revision"]==sync["revision"] and not row["approval"]
                    and not row["batch_id"] and not row.get("outcome")
                    and sync["firm"]==firm["id"] and not sync["dirty"]
                    and row["fields"]==Client.payload(firm,local),"stale")
            require(identity(local["fields"]) not in session.history_keys,"symfonia_match")
            choice=shared.automatic_choice(firm,snapshot,row)
            approved=client.approve(firm,row,choice)
            require(approved["revision"]==row["revision"]+1,"stale")
            rows[i]=dict(local,sync=dict(sync,revision=approved["revision"]))
            session.ready[i]=(row["id"],approved["revision"])
            session.booking_errors.pop(i,None)
            session.matches[i]="registered"
            if not choice["party"]:
                c=approved["card"]
                snapshot["cards"].append(dict(id=approved["party"],name=c["name"],nip=c.get("nip"),
                    address={v:c[k] for k,v in shared.ADDRESS.items() if v},active=True,
                    test_only=False,fk_position=None))
                snapshot["ids"].append(dict(contractor_id=approved["party"],txt_id=approved["txtId"]))
        except (ValueError,TypeError,KeyError,IndexError,ArithmeticError,OSError) as exc:
            session.booking_errors[i]=str(exc) if isinstance(exc,ValueError) else "request"
    if rows!=session.rows:
        session.persist(rows,session.events)


def export_ready(session, root):
    from . import shared
    client,firm=session.remote
    snapshot=client.workspace(firm)
    history=storage.csv_history(root,firm)[0] | session.history_keys
    expected=set(session.ready.values())
    rows=[r for r in snapshot["rows"] if (r["id"],r["revision"]) in expected]
    require(len(rows)==len(expected) and all(shared.state(r)=="ready" and
            identity(r["fields"]["fields"]) not in history for r in rows),"stale")
    path=shared.export(client,firm,snapshot,rows,storage.exports(root,firm,rows))
    for i in session.ready:
        session.matches[i]="file_created"
    session.ready.clear()
    storage.save_alerts(session)
    return path


def recognize(session, indices, progress=None, *, auto_sync=False):
    saved=[]
    def finish(status):
        if saved:
            approve_saved(session,saved)
            stats["ready"]=sum(i in session.ready for i in saved)
            stats["anomalies"]+=len(saved)-stats["ready"]
        session.last_run=stats
        storage.save_alerts(session)
        return done,status
    done = 0
    stats = dict(saved=0, anomalies=0, foreign=0, conflict=0)
    for i in indices:
        row = session.rows[i]
        if session.matches[i] not in ("draft", "review") or row["checked"] or row["decision"]:
            continue
        if progress:
            progress(f"Gemini + OCR   {done+1}/{len(indices)}    "+row["name"])
        try:
            result = session.recognize(i)
        except (ValueError, RuntimeError, OSError) as exc:
            return finish(str(exc) if isinstance(exc, ValueError) else "no_pdf")
        if not result.get("fields") or (result["status"] != "ok" and not result.get("issueCheck")):
            if result["status"] in ("review","size","too_long","incomplete"):
                session.check_errors = getattr(session, "check_errors", {})
                session.check_errors[i] = [result.get("reason", result["status"])]
                stats["anomalies"]+=1
                done+=1
                continue
            return finish(result["status"])
        fields = merge(row, result)
        accepted = False
        anomalies = []
        if auto_sync:
            preview = _preview_matches(session, i, fields)
            accepted, anomalies = can_auto_accept(
                session, i, fields, issue_check=result.get("issueCheck"), matches=preview
            )
        firm_id = session.remote[1]["id"] if accepted and hasattr(session, "remote") else None
        session.check_errors=getattr(session,"check_errors",{})
        session.check_errors[i]=anomalies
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
                    saved.append(i)
                elif counts.get("exists"):
                    session.matches[i] = "registered"
                elif counts["conflict"]:
                    session.check_errors[i]=["version_conflict"]
                    stats["conflict"] += 1
                else:
                    stats["anomalies"] += 1
            elif "foreign_firm" in anomalies:
                stats["foreign"] += 1
            else:
                stats["anomalies"] += 1
        done += 1
    return finish("ok")


def merge(row,result):
    f = dict(result["fields"])
    # Gemini sometimes copies the printed Polish date despite the ISO prompt.
    for key in ("issue", "operation"):
        if f.get(key):
            try:
                f[key] = intake.issue_iso(f[key])
            except ValueError:
                f.setdefault("ocrReview", []).append(key)
    if not f.get("operation") and f.get("issue") and "operation" not in f.get("ocrReview", []):
        f["operation"] = f["issue"]
    if f.get("number"):
        f["number"]=identifier(f["number"])
    check = result.get("issueCheck")
    prior = row["fields"]
    if check and check.get("ocrOnly"):
        # Check both earlier reads before trusting an OCR-only date.
        conflict = bool({"multiple_issue", "conflict_issue", "invalid_date"} & set(row.get("source", ())))
        for source in (prior, row.get("segment") or {}):
            other = source.get("issue")
            if not other:
                continue
            try:
                other = intake.issue_iso(other)
            except ValueError:
                if not re.search(r"\d", other):
                    continue
            if other != f["issue"]:
                conflict = True
                break
        if conflict:
            check.update(confirmed=False, ambiguous=True)
            f.setdefault("ocrReview", []).append("issue")
    segment.compare(row.get("segment"),f,check)
    if not f.get("kind"):
        f["kind"]=prior.get("kind","other")
    if prior.get("kind") in ("correction","proforma","advance") and prior["kind"]!=f["kind"]:
        f["kind"]=prior["kind"]
        f.setdefault("ocrReview",[]).append("kind")
    if prior.get("ksef"):
        if f.get("ksef") and prior["ksef"]!=f["ksef"].upper():
            f.setdefault("ocrReview",[]).append("ksef")
        f["ksef"]=prior["ksef"]
    from .validate import reconcile, vat_rate
    for key in ("items", "vatGroups"):
        for item in f.get(key) or []:
            if isinstance(item.get("rate"), str):
                item["rate"] = vat_rate(item["rate"])
    try:
        reconcile(f)
    except (ValueError,TypeError,KeyError):
        f.setdefault("ocrReview",[]).extend(["net","vat","gross","vatGroups"])
    return f
