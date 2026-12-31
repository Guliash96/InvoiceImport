"""Read the selected FK directory. Never infer a local FK position from an external ID."""
from hashlib import sha256
from uuid import UUID
from pathlib import Path
import re
from .domain import nip, require


def _field(block,key):
    values=re.findall(r"^[ \t]*"+key+r"[ \t]*=(.*)$",block,re.M)
    require(len(values)==1,"directory_format")
    raw=values[0].strip().encode("latin1")
    try:
        return raw.decode("utf8")
    except UnicodeDecodeError:
        return raw.decode("cp1250",errors="replace")


def _name(value):
    return "".join(ch for ch in value.casefold() if ch.isalnum())


def load(path,owner):
    return parse_directory(Path(path).read_bytes(),owner)


def parse_directory(raw,owner):
    text=raw.decode("latin1").replace("\r","")
    header,*blocks=text.split("\nKontrahent{\n")
    require(nip(_field(header,"NIP"))==nip(owner),"directory_owner")
    require(blocks and len(blocks)==len(re.findall(r"^[ \t]*pozycja\s*=",text,re.M)),"directory_format")
    positions=set()
    people={}
    by_tax={}
    by_name={}
    for block in blocks:
        pos=_field(block,"pozycja")
        require(re.fullmatch(r"[1-9][0-9]*",pos) and pos not in positions,"directory_position")
        positions.add(pos)
        name=_name(_field(block,"nazwa"))
        active=_field(block,"aktywny")=="1"
        raw_tax=_field(block,"NIP")
        try:
            tax=nip(raw_tax)
        except ValueError:
            tax=None
        if not raw_tax and active:
            people[pos]=name
        if name:
            by_name.setdefault(name,set()).add(pos)
        if tax:
            by_tax.setdefault(tax,[]).append((pos,name,active))
    return dict(nip=nip(owner),digest=sha256(raw).hexdigest(),by_tax=by_tax,by_name=by_name,people=people)


def person_key(party):
    """F2 fk_contract.check_party and batches: confirmed reference, never a name as ID."""
    ref = party.get("personRef")
    require(isinstance(ref,str) and str(UUID(ref)) == ref and not party.get("nip")
            and not party.get("vatId") and party.get("country","PL")=="PL","card_conflict")
    return "person:"+ref


def check_person(buyer,card):
    key = person_key(buyer)
    name = buyer.get("personName") or ""
    require(buyer.get("role")=="buyer" and key==person_key(card) and name==card.get("name")
            and any(c.isalpha() for c in name) and not any(c.isdigit() for c in name)
            and re.fullmatch(r"[0-9]{2}-[0-9]{3}",buyer.get("postalCode") or "")
            and all(buyer.get(k) and buyer[k]==card.get(k) for k in ("street","house","postalCode","city"))
            and buyer.get("unit")==card.get("unit"),"card_conflict")
    return key


def available_format(number):
    # F2 annual_fk.available_format and legacy_ids.strong
    if not 700_000_001 <= number <= 799_999_999:
        return False
    try:
        nip(f"{number:010d}")
        return False
    except ValueError:
        return sum(int(d)*w for d,w in zip(f"{number:011d}",(1,3,7,9,1,3,7,9,1,3,1))) % 10 != 0


def prepare_ids(ids,cards,previous=()):
    """F2 party_id for an explicit complete test snapshot. No live counter writes."""
    if not ids or "next" not in ids:
        return ids
    result=dict(ids,byNip=dict(ids["byNip"]),byPerson=dict(ids.get("byPerson",{})))
    bindings=set()
    for meta in previous:
        for record in meta["documents"].values():
            kid=record["txtId"]
            if record.get("partyKey"):
                key=record["partyKey"]
                mapping=result["byPerson" if key.startswith("person:") else "byNip"]
                require(mapping.setdefault(key,kid)==kid,"txt_id")
            bindings.add(kid)
    used={int(v) for m in ("byNip","byPerson") for v in result[m].values()}
    used.update(int(v) for v in bindings)
    require(isinstance(ids.get("reserved"),list),"txt_id")
    used.update(int(v) for v in ids["reserved"])
    number=ids["next"]
    require(type(number) is int and 700_000_001 <= number <= 800_000_000,"txt_id")
    for key, card in sorted(cards.items()):
        if not card.get("new"):
            continue
        person="personRef" in card
        require(key==(person_key(card) if person else nip(card["nip"])),"card_conflict")
        mapping=result["byPerson" if person else "byNip"]
        if key in mapping:
            continue
        while number <= 799_999_999 and (number in used or not available_format(number)):
            number+=1
        require(number<=799_999_999,"txt_id")
        mapping[key]=str(number)
        number+=1
    result["next"]=number
    return result


def resolve(directory,owner,card,ids):
    require(directory and directory["nip"]==nip(owner),"directory_owner")
    person="personRef" in card
    tax=person_key(card) if person else nip(card["nip"])
    require(tax!=nip(owner),"card_conflict")
    found=directory["by_tax"].get(tax,[])
    name=_name(card["name"])
    require(name,"incomplete_card")
    if person and directory["by_name"].get(name):
        pos=str(card.get("fk"))
        require(directory["by_name"][name]=={pos} and directory["people"].get(pos)==name,
                "card_conflict")
        found=[(pos,name,True)]
    require(len(found)<=1,"directory_duplicate")
    if found:
        pos,actual,active=found[0]
        require(active and actual==name and not card.get("new"),"card_conflict")
        require(card.get("fk")==int(pos),"directory_position")
    else:
        require(not directory["by_name"].get(name),"card_conflict")
        require(card.get("new") is True and card.get("fk") is None,"directory_missing")
        pos=None
    require(ids and nip(ids["nip"])==nip(owner),"id_owner")
    mapping=ids.get("byPerson",{}) if person else ids["byNip"]
    kid=mapping.get(tax)
    require(isinstance(kid,str) and re.fullmatch(r"[1-9][0-9]{4,10}",kid)
            and int(kid)>65535 and sum(str(x)==kid for m in ("byNip","byPerson") for x in ids.get(m,{}).values())==1,"txt_id")
    return dict(card, txtId=kid, position=pos, **({} if person else {"nip":tax}))


def from_book(path,owner,directory):
    """Use only the selected company's validated mappings; never change the register."""
    import json
    state=json.loads(Path(path).read_bytes())
    book=state["firms"].get(nip(owner))
    require(book and directory["nip"]==nip(owner),"id_owner")
    ids={}
    seen=set()
    for pos,entry in book.get("fk",{}).items():
        kid=entry["txtId"]
        require(kid not in seen and str(int(kid)-65535)==entry["amsKey"],"txt_id")
        seen.add(kid)
        tax=entry.get("nip")
        if not tax:
            continue
        rows=directory["by_tax"].get(tax,[])
        if len(rows)==1 and rows[0]==(pos,_name(entry["name"]),True):
            ids[tax]=kid
    for tax,kid in book.get("cards",{}).items():
        require(str(kid) not in seen and tax not in ids,"txt_id")
        seen.add(str(kid))
        ids[tax]=str(kid)
    return dict(nip=nip(owner),byNip=ids)
