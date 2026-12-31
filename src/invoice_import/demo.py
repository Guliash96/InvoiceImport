"""In-memory two-sided example for a partner walkthrough. Never opens a network connection."""
from copy import deepcopy
from datetime import datetime, timezone
from uuid import uuid4

from .cloud import Client
from .domain import require
from .fk_cards import available_format


def uid():
    return str(uuid4())


def now():
    return datetime.now(timezone.utc).isoformat()


class Demo:
    role = "manager"

    def __init__(self):
        self.firm = dict(id=uid(),name="Atelier Północ  /  DEMO",nip="0000000017",year=2026)
        self.actor = uid()
        self.data = dict(rows=[],accounts=[],cards=[],ids=[],events=[],batches=[])
        for code,title in [("201-3-1","Odbiorcy"),("202-3-1","Dostawcy"),("221-1","VAT należny"),
                           ("221-2","VAT naliczony"),("402-1","Energia"),("403-10","Najem"),
                           ("403-15","Rata leasingowa"),("702-2","Sprzedaż usług"),("844-2","Zaliczki")]:
            self.data["accounts"].append(dict(code=code,name=title,postingAllowed=None,
                                        directory="Kontrahenci" if code.startswith("20") else ""))
        self.data["cards"].append(dict(id=uid(),name="Biuro Demo",nip="0000000023",fk_position=42,
            active=True,test_only=False,address=dict(ulica="Testowa",dom="8",lokal="",kodpocz="00-001",miejscowosc="Testowo")))
        for i,(number,title,cat,net,vat,gross) in enumerate([
                ("FV/12/001","Najem biura","rent","1600.00","368.00","1968.00"),
                ("FS/12/002","Projekt","services","750.00","172.50","922.50"),
                ("ZAL/12/003","Zaliczka","services","200.00","46.00","246.00")]):
            line = dict(rate="23",net=net,vat=vat,gross=gross)
            f = dict(number=number,issue="2026-12-10",currency="PLN",kind="advance" if i==2 else "invoice",
                     seller=self.firm["nip"] if i else "0000000023",buyer=["0000000017","","0000000023"][i],
                     net=net,vat=vat,gross=gross,items=[dict(line,description=title,category=cat)],vatGroups=[line])
            self.save_invoice(self.firm,dict(fields=f,checked=i!=2,decision="",reason="",digest=str(i)*64),0)

    def workspace(self,firm):
        require(firm==self.firm,"foreign_firm")
        return deepcopy(self.data)

    def heads(self,firm):
        return [{k:r[k] for k in ("id","revision","batch_id")} for r in self.data["rows"]]

    def log(self,event):
        self.data["events"].insert(0,dict(actor=self.actor,event=event,created_at=now()))

    def save_invoice(self,firm,row,revision):
        payload = Client.payload(firm,row)
        r = next((r for r in self.data["rows"] if r["digest"]==row["digest"]),None)
        if r is None:
            require(not revision,"stale")
            r = dict(id=uid(),company_id=firm["id"],digest=row["digest"],revision=0,batch_id=None)
            self.data["rows"].append(r)
        require(not r["batch_id"] and r["revision"]==revision,"stale")
        tax = payload["fields"]["seller"] if payload["fields"]["buyer"]==firm["nip"] else payload["fields"]["buyer"]
        match = next((c["id"] for c in self.data["cards"] if tax and c["nip"]==tax and c["active"]),None)
        r.update(fields=deepcopy(payload),revision=revision+1,approval=None,contractor_id=match,
                 changed_at=now(),changed_by=self.actor)
        self.log("invoice:"+r["id"]+":"+str(r["revision"]))
        return dict(revision=r["revision"])

    def approve(self,firm,row,choice):
        r = next(r for r in self.data["rows"] if r["id"]==row["id"])
        require(not r["batch_id"] and r["revision"]==row["revision"],"stale")
        party = choice["party"]
        if not party:
            from .shared import ADDRESS
            c = choice["card"]
            party = uid()
            self.data["cards"].append(dict(id=party,name=c["name"],nip=c.get("nip"),active=False,
                test_only=True,fk_position=None,address={v:c[k] for k,v in ADDRESS.items() if v}))
        used = {x["contractor_id"]:x["txt_id"] for x in self.data["ids"]}
        if party not in used:
            n = max(used.values(),default=700000000)+1
            while not available_format(n):
                n+=1
            self.data["ids"].append(dict(contractor_id=party,txt_id=n))
            used[party] = n
        a = dict(choice,party=party,revision=r["revision"]+1,txtId=str(used[party]))
        r.update(approval=a,revision=a["revision"],contractor_id=party,changed_at=now())
        self.log("approve_test:"+row["id"])
        return a

    def issue(self,firm,manifest):
        rows = {r["id"]:r for r in self.data["rows"]}
        for m in manifest:
            r = rows[m["id"]]
            require(not r["batch_id"] and r["approval"] and r["revision"]==m["revision"],"stale")
        bid = uid()
        for m in manifest:
            rows[m["id"]]["batch_id"] = bid
        self.data["batches"].insert(0,dict(id=bid,created_at=now(),manifest=manifest,status="test_created"))
        self.log("test_batch:"+bid)
        return bid
