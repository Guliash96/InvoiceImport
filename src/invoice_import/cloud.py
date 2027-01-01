"""InvoiceImport cloud onboarding. Only the publishable key belongs in a client."""
import http.client
import json
from contextlib import closing
from pathlib import Path
import re
import time

from . import fk_cards, reference
from .domain import identifier, ksef_key, nip, require

HOST = "mpuoqbsittklnsxnyfmb.supabase.co"
PUBLIC_KEY = "sb_publishable_1S1XnJWxezrcZNMh03QU_A_Z2ZaN_jz"


class Client:
    def __init__(self):
        self.profile = {}
        self.email = ""
        self.firms = []
        self.hidden = set()
        self.token = ""
        self.role = ""
        self.refresh_token = ""
        self.expires = 0

    def remember(self,data):
        self.token = data["access_token"]
        self.refresh_token = data.get("refresh_token","")
        self.expires = time.monotonic()+data.get("expires_in",3600)-60

    def logout(self):
        token = self.token
        self.__init__()
        if token:
            try:
                with closing(http.client.HTTPSConnection(HOST,timeout=4)) as conn:
                    conn.request("POST","/auth/v1/logout?scope=local",headers={"apikey":PUBLIC_KEY,"Authorization":"Bearer "+token})
                    conn.getresponse().read()
            except (OSError,http.client.HTTPException):
                pass

    def workspace_rpc(self,op="profile",**args):
        data=self.call("/rest/v1/rpc/workspace",dict(op=op,args=args))
        if op in ("profile","member","settings"):
            self.profile=data
            self.role=data["role"]
        return data

    def edge(self,action,**args):
        response=self.call("/functions/v1/invoice-ai",dict(action=action,**args))
        if "budget" in response:
            self.profile["budget"]=response["budget"]
        if response.get("error"):
            raise ValueError(response["error"])
        return response

    def events(self,company,rows):
        try:
            for start in range(0,len(rows),500):
                self.workspace_rpc("events",firm=company["id"],rows=rows[start:start+500])
        except (ValueError,OSError,http.client.HTTPException):
            # Do not mark a saved invoice as failed because nonfinancial telemetry failed.
            self.profile["incomplete"]=True

    def call(self, endpoint, payload=None):
        if self.token and self.refresh_token and endpoint.startswith(("/rest/","/functions/")) and time.monotonic()>=self.expires:
            self.remember(self.call("/auth/v1/token?grant_type=refresh_token",dict(refresh_token=self.refresh_token)))
        headers = {"apikey": PUBLIC_KEY, "Content-Type": "application/json"}
        if self.token and not endpoint.startswith("/auth/"):
            headers["Authorization"] = "Bearer " + self.token
        with closing(http.client.HTTPSConnection(HOST, timeout=145 if endpoint.startswith("/functions/") else 40)) as conn:
            body = json.dumps(payload,ensure_ascii=False).encode() if payload is not None else None
            conn.request("POST" if body else "GET",endpoint,body,headers)
            reply = conn.getresponse()
            raw = reply.read()
            if reply.status >= 300:
                if endpoint.startswith("/functions/"):
                    for error in ("missing_key","limit","size","role","model","login","uncertain"):
                        if ('"'+error+'"').encode() in raw:
                            raise ValueError(error)
                if b'"stale"' in raw or b'"P0002"' in raw:
                    raise ValueError("stale")
                for key in ("ambiguous_id","id_history_required","ksef"):
                    if ('"'+key+'"').encode() in raw:
                        raise ValueError(key)
                if b'"conflict"' in raw:
                    raise ValueError("card_conflict")
                raise ValueError({401:"login",403:"role",409:"duplicate",429:"limit"}.get(
                    reply.status,"login" if endpoint.startswith("/auth") else "request"))
            return json.loads(raw) if raw else None

    def login(self,email,password,signup=False):
        self.logout()
        path = "signup" if signup else "token?grant_type=password"
        data = self.call("/auth/v1/"+path,dict(email=email.strip(),password=password))
        if signup:
            return
        self.remember(data)
        self.email=data["user"]["email"]
        self.workspace_rpc()
        self.hidden = {r["company_id"] for r in self.call("/rest/v1/hidden_companies?select=company_id")}
        self.firms = self.call("/rest/v1/companies?select=id,name,nip,year&order=name")
        return self.firms

    def create(self,payload):
        require(self.role in ("admin","manager"),"role")
        return self.call("/rest/v1/rpc/add_company",{"payload":payload})



    def pages(self,table,query):
        rows=[]
        while True:
            batch=self.call(f"/rest/v1/{table}?{query}&limit=500&offset={len(rows)}")
            rows.extend(batch)
            if len(batch)<500:
                return rows

    def sources(self,company):
        scope="company_id=eq."+company["id"]
        accounts=self.pages("accounts",scope+f"&year=eq.{company['year']}&select=details&order=code")
        require(accounts,"plan")
        matches={}
        cards=self.pages("contractors",scope+"&select=nip,fk_position&active=eq.true&order=id&address->>needsReview=is.null")
        for card in cards:
            try:
                key=nip(card["nip"])
            except ValueError:
                continue
            if card["fk_position"]:
                matches.setdefault(key,[]).append(card["fk_position"])
        return dict(nip=company["nip"],year=str(company["year"]),
                    accounts=[a["details"] for a in accounts]),matches

    def scoped(self,company,table,columns,order="id",extra=""):
        return self.pages(table,"company_id=eq."+company["id"]+"&select="+columns+"&order="+order+extra)

    def heads(self,company):
        return self.scoped(company,"invoices","id,revision,batch_id")

    def workspace(self,company):
        rows = self.scoped(company,"invoices","company_id,id,digest,fields,revision,batch_id,approval,"
                           "contractor_id,changed_at,changed_by,outcome","issued.desc,id")
        plan = self.scoped(company,"accounts","details","code","&year=eq."+str(company["year"]))
        require(plan,"wrong_plan")
        return dict(rows=rows,accounts=[x["details"] for x in plan],
            cards=self.scoped(company,"contractors","id,nip,name,fk_position,address,active,test_only","id","&test_only=eq.false"),
            ids=self.scoped(company,"contractor_ids","contractor_id,txt_id","contractor_id"),
            batches=self.scoped(company,"import_batches","id,manifest,status,created_at,results",
                                "created_at.desc,id","&status=eq.issued"),
            events=self.scoped(company,"audit_log","id,event,actor,created_at","id.desc"))

    def approve(self,company,row,choice):
        return self.call("/rest/v1/rpc/approve_invoice",dict(firm=company["id"],inv=row["id"],
                         expected=row["revision"],choice=choice))

    def issue(self,company,manifest):
        return self.call("/rest/v1/rpc/issue_batch",dict(firm=company["id"],docs=manifest))

    def outcome(self,firm,row,decision,reason):
        return self.call("/rest/v1/rpc/import_result",dict(firm=firm["id"],bid=row["batch_id"],
                         inv=row["id"],decision=decision,reason=reason))

    def edit_address(self,firm,card,details):
        return self.call("/rest/v1/rpc/edit_address",dict(firm=firm["id"],party=card["id"],
                         previous=card["address"],details=details))

    def invoice(self,company,digest):
        require(re.fullmatch("[a-f0-9]{64}",digest),"digest")
        rows=self.call("/rest/v1/invoices?company_id=eq."+company["id"]+
                       "&digest=eq."+digest+"&select=fields,revision")
        return rows[0] if rows else None

    def find(self,company,fields):
        """The stored invoice with the same seller, year and number, whatever file it came from."""
        from .quick import identity
        key=identity(fields)
        if not key:
            return None
        rows=self.scoped(company,"invoices","digest,fields,revision,batch_id,seller_nip,issued,number",
                         extra="&seller_nip=eq."+key[0])
        return next((r for r in rows if identity(dict(seller=r["seller_nip"],issue=r["issued"],
                     number=r["number"]))==key),None)

    def save_invoice(self,company,row,revision):
        data=self.payload(company,row)
        return self.call("/rest/v1/rpc/save_invoice",dict(firm=company["id"],fingerprint=(row.get("sync") or {}).get("digest") or row["digest"],
                                                        expected=revision,data=data))

    @staticmethod
    def payload(company,row):
        fields=dict(row["fields"])
        for role in ("seller","buyer"):
            if fields.get(role):
                fields[role]=nip(fields[role])
        require(fields.get("seller") and company["nip"] in (fields["seller"],fields.get("buyer"))
                and fields.get("number") and fields.get("issue","")[:4]==str(company["year"]),"company")
        require((fields["seller"]==company["nip"]) != (fields.get("buyer")==company["nip"]), "company")
        require(fields.get("kind")!="proforma","local_only")
        fields["number"] = identifier(fields["number"])
        fields["ksef"] = ksef_key(fields.get("ksef"))
        require(not fields["ksef"] or re.fullmatch(r"[A-Z0-9]{10}-[0-9]{8}-[A-Z0-9]{12}-[A-Z0-9]{2}",fields["ksef"]), "ksef")
        return dict(fields=fields,checked=row["checked"],reason=row["reason"],decision=row["decision"])


def prepare(name,tax,year,plan_file,directory_file):
    plan=reference.read_plan(plan_file)
    tax=nip(tax or plan["nip"])
    year=year or str(plan["year"])
    require(name.strip() and re.fullmatch("[0-9]{4}",year),"company")
    require(plan["nip"]==tax and str(plan["year"])==year and plan["accounts"]
            and all(a["name"].strip() for a in plan["accounts"]),"plan")
    raw=Path(directory_file).read_bytes()
    directory=fk_cards.parse_directory(raw,tax)
    cards=[]
    for block in raw.decode("latin1").replace("\r","").split("\nKontrahent{\n")[1:]:
        def field(key):
            return fk_cards._field(block,key)
        address={}
        for key in ("kodPocztowy","kodpocz","miejscowosc","ulica","dom","lokal","krajKod"):
            if re.search(r"^[ \t]*"+key+r"[ \t]*=",block,re.M):
                value=field(key)
                if "\ufffd" in value:
                    address["needsReview"]=True
                    value=value.split("\ufffd")[0]
                address["kodpocz" if key=="kodPocztowy" else key]=value
        require(field("aktywny") in ("0","1") and field("nazwa") and
                "\ufffd" not in field("nazwa"),"directory")
        cards.append(dict(name=field("nazwa"),nip=field("NIP"),position=int(field("pozycja")),
                          active=field("aktywny")=="1",address=address))
    return dict(name=name.strip(),nip=tax,year=int(year),planNip=plan["nip"],
                directoryNip=directory["nip"],planYear=int(plan["year"]),
                accounts=plan["accounts"],contractors=cards)
