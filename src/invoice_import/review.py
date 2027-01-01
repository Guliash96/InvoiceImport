"""Local review of one P4 workspace. No automatic network or export."""
from collections import Counter
from copy import deepcopy
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from contextlib import closing

import pymupdf as pdf

from . import gemini, intake, rules, reference, checks, trade, duplicates, fk_cards
from .validate import totals
from .domain import identifier, nip, require, year_bounds


def invoice_pdf(source, pages):
    """Render only selected consecutive pages. Drop hidden layers and attachments."""
    require(pages and pages == list(range(pages[0], pages[-1]+1)), "pages")
    with pdf.open(stream=source, filetype="pdf") as src, pdf.open() as out:
        require(1 <= pages[0] <= pages[-1] <= len(src), "pages")
        for n in pages:
            page = src[n-1]
            dest = out.new_page(width=page.rect.width, height=page.rect.height)
            dest.insert_image(dest.rect, stream=intake.image(page))
        return out.tobytes(deflate=True, no_new_id=True)


class Review:
    def __init__(self, work, batch, year, actor, *, reference_files=None):
        self.work = Path(work)
        self.year = year
        year_bounds(year)
        self.actor = actor.strip()
        require(self.actor, "actor")
        self.owner = nip(batch["scope"]["owner"])
        self.path = self.work / f"review-{year}.json"
        self.ledger = self.work / "attempts.sqlite"
        self.rows = []
        self.events = []
        self.scope = batch["scope"]
        for name, file in batch["files"].items():
            for doc in file["documents"] or [dict(issues=[file.get("error", "empty")])]:
                self.rows.append(dict(name=name, pages=doc.get("pages", []),
                                      output=doc.get("output"), digest=doc.get("digest"),
                                      fields=doc.get("fields", {}).copy(), source=[e for e in doc.get("issues", []) if e!="advance_purchase"],
                                      decision="", reason="", checked=False))
        if self.path.exists():
            saved = json.loads(self.path.read_bytes())
            require(saved["scope"] == self.scope and len(saved["rows"]) == len(self.rows), "scope")
            for row, prior in zip(self.rows, saved["rows"]):
                require(all(row[k] == prior[k] for k in ("name", "pages", "digest", "output")), "scope")
                row.update({k: prior[k] for k in ("fields", "decision", "reason", "checked", "sync") if k in prior})
            self.events = saved["events"]
        case = self.work / "accounting.json"
        self.context = json.loads(case.read_bytes()) if case.exists() else {}
        self.directory_path = self.work/"kontrahenci.txt"
        self.book_path = None
        self.directory_token = None
        self.reference = None
        if reference_files:
            plan_path, cards_path = reference_files
            plan = reference.read_plan(plan_path)
            wanted = []
            for row in self.rows:
                try:
                    wanted.append(nip(row["fields"].get("seller")))
                except ValueError:
                    continue
            self.reference = plan, reference.directory(cards_path,plan["nip"],wanted)
        self.refresh()

    def data(self, i):
        row = self.rows[i]
        path = (self.work / row["output"]).resolve()
        require(path.is_relative_to(self.work.resolve()), "path")
        data = path.read_bytes()
        require(sha256(data).hexdigest() == row["digest"], "changed")
        return data

    def recognize(self, i, *, send=gemini._request):
        require(self.rows[i]["fields"].get("kind")!="proforma","unsupported_kind")
        require("foreign_firm" not in self.rows[i]["source"],"foreign_firm")
        data = self.data(i)
        count = len(self.rows[i]["pages"])
        if send is gemini._request:
            require(hasattr(self,"remote"),"login")
            rendered = invoice_pdf(data,list(range(1,count+1)))
            if len(rendered)>6*1024**2 and count<=30:
                from .segment import packet
                with pdf.open(stream=data,filetype="pdf") as src:
                    rendered,n=packet(src,0)
                    if n!=count:
                        return dict(status="size")
            return gemini.recognize_cloud(*self.remote,rendered,self.rows[i]["digest"],source=data,reference=self.reference)
        categories = sorted({key for policy in self.context.get("rules",{}).values()
                             for key in policy.get("categories",{})})
        return gemini.benchmark(self.ledger, "details_pdf", invoice_pdf(data, list(range(1, count+1))),
                                send=send, categories=categories or gemini.CATEGORIES)

    def usage(self):
        if not self.ledger.exists():
            return 0, 0
        with closing(sqlite3.connect(self.ledger)) as db:
            return db.execute("SELECT COUNT(*),COALESCE(SUM(micro_usd),0) FROM attempts").fetchone()

    def update(self, i, fields, action="edit", reason="", checked=False, *, firm=None):
        require(action in ("edit", "defer", "duplicate", "exclude", "recognize"), "action")
        require(action not in ("exclude", "duplicate") or reason.strip(), "reason")
        old = self.rows[i]
        new = dict(old, fields=deepcopy(fields), reason=reason.strip(), checked=checked,
                   decision=action if action in ("defer", "duplicate", "exclude") else "")
        if firm:
            sync = old.get("sync") or {}
            stored = dict(digest=sync["digest"]) if sync.get("firm")==firm and sync.get("digest") else {}
            new["sync"] = dict(**stored, firm=firm, dirty=True,
                               revision=sync.get("revision",0) if sync.get("firm")==firm else 0)
        else:
            new.pop("sync",None)
        keys = ("fields", "reason", "checked", "decision")
        event = dict(actor=self.actor, time=datetime.now(timezone.utc).isoformat(), index=i,
                     action=action, before={k: old[k] for k in keys}, after={k: new[k] for k in keys})
        rows = self.rows.copy()
        rows[i] = new
        events = self.events + [event]
        self.persist(rows,events)

    def persist(self,rows,events):
        stored = [{k: v for k,v in row.items() if k not in ("illustration","postings","status","issues","direction")}
                  for row in rows]
        intake._write(self.path, json.dumps(dict(scope=self.scope, rows=stored, events=events),
                                            ensure_ascii=False).encode())
        self.rows, self.events = rows, events
        self.refresh()

    def document(self, row):
        f = row["fields"]
        doc = deepcopy(self.context.get("documents", {}).get(row["digest"], {}))
        for role in ("seller", "buyer"):
            doc.setdefault(role, {}).update(role=role, nip=f.get(role))
        for field in ("number", "kind", "currency", "net", "vat", "gross", "items", "vatGroups", "ocrPrintedVat", "ocrTurnoverExemption"):
            if field in f:
                if field in ("items","vatGroups"):
                    prior = doc.get(field,[])
                    doc[field] = [dict(prior[i] if i<len(prior) else {}, **item)
                                  for i,item in enumerate(f[field])]
                else:
                    doc[field] = f[field]
        if any(k in f for k in gemini.TRADE):
            doc["tradeRead"] = True
            for role in ("seller", "buyer"):
                for key, suffix in (("country", "Country"), ("vatId", "VatId")):
                    value = f.get(role+suffix, "").strip().upper()
                    prior = doc[role].get(key)
                    if prior and prior.upper() != value:
                        doc["conflicts"] = True
                    doc[role][key] = value
            for key in ("reverseCharge", "foreignVat", "exception"):
                if doc.get(key) and doc[key] != "no" and f.get(key) != doc[key]:
                    doc["conflicts"] = True
                doc[key] = f.get(key, "")
        doc.setdefault("kind", "other")
        doc.setdefault("dates", {})["issue"] = f.get("issue")
        doc["digest"] = row["digest"]
        return doc

    def refresh(self):
        docs = [self.document(r) for r in self.rows]
        seen = set()
        for row, doc in zip(self.rows, docs):
            f = row["fields"]
            problems = [] if row["checked"] else list(row["source"])
            if not row["output"]:
                problems.append("no_pdf")
            if doc["kind"]=="proforma":
                row.update(direction=None,issues=problems,illustration=[],postings=[],
                           status=row["decision"] or ("review" if problems else "proforma"))
                continue
            if doc["kind"] not in ("invoice", "advance"):
                problems.append("unsupported_kind")
            direction, _, reasons = checks.classify({"nip": self.owner}, doc)
            row["direction"] = direction
            flags = trade.signals(doc, direction)
            problems.extend(flags)
            if doc.get("conflicts"):
                problems.append("conflicting_sources")
            try:
                if direction=="sale" and doc["buyer"].get("personRef") and not flags:
                    values = f
                    seller = nip(f["seller"])
                    buyer = fk_cards.person_key(doc["buyer"])
                    require(seller==self.owner and f.get("number","").strip(),"fields")
                    require(date.fromisoformat(f.get("issue") or "").isoformat()==f["issue"],"issue")
                    totals(f)
                elif flags:
                    values = f
                    problems.extend(k for k in reasons if not k.startswith("own_"))
                    seller = duplicates.identity(doc["seller"])
                    require(seller and values.get("number", "").strip(), "fields")
                    require(date.fromisoformat(values.get("issue") or "").isoformat() == values["issue"], "issue")
                    totals(values)
                    if seller[0] == "PL":
                        seller = seller[1]
                else:
                    values = gemini.parse(json.dumps({k: f.get(k) for k in gemini.FIELDS}))
                    seller, buyer = nip(values["seller"]), nip(values["buyer"])
                    if self.owner not in (seller, buyer):
                        problems.append("foreign_firm")
                if not values["issue"].startswith(self.year+"-"):
                    problems.append("outside_year")
                key = seller, values["issue"][:4], identifier(values["number"]).upper()
                if key in seen:
                    problems.append("duplicate_candidate")
                if row["decision"] not in ("exclude", "duplicate"):
                    seen.add(key)
            except ValueError:
                problems.append("fields")
            row["postings"] = []
            row["illustration"] = []
            if self.reference and not flags and not doc.get("conflicts"):
                warnings, examples = reference.preview(*self.reference,self.owner,self.year,doc,f.get("split") or None)
                problems.extend(warnings)
                if not row["decision"]:
                    row["illustration"] = examples
            elif not self.context:
                problems.append("accounting")
            elif not problems:
                ctx = self.context
                party = buyer if seller == self.owner else seller
                history = ctx.get("history")
                result = rules.propose(dict(nip=self.owner, firmId=ctx.get("firmId")), doc, self.year,
                                       ctx["plan"], ctx["rules"], ctx["cards"].get(party),
                                       history=history, split=f.get("split") or None)
                problems.extend(result["issues"])
                row["postings"] = result["postings"]
            if row["decision"]:
                row["postings"] = []
            row["issues"] = list(dict.fromkeys(problems))
            row["status"] = row["decision"] or ("review" if problems else "draft")

    def report(self):
        for i,row in enumerate(self.rows):
            if row["output"]:
                self.data(i)
        rows = [{k: row[k] for k in ("name", "pages", "direction", "status", "issues", "reason", "postings")}
                for row in self.rows]
        result = dict(nip=self.owner, year=self.year, counts=Counter(r["status"] for r in rows), rows=rows)
        path = self.work / f"report-{self.year}.json"
        intake._write(path, json.dumps(result, indent=2, ensure_ascii=False).encode())
        return path
