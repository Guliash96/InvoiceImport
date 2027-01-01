"""Compare Gemini's per-page regions with OCR. A crop never contains a suggested answer."""
import base64
import http.client
import json
import re
import subprocess

from . import intake, recheck, validate
from .domain import nip, require

ROLES = ("buyer", "seller")
FIELDS = (*ROLES, "number", "issue", "net", "vat", "gross", "currency")


def boxes(regions, count):
    result = {}
    if not isinstance(regions, list):
        return result
    for r in regions:
        if not isinstance(r, dict) or r.get("field") not in FIELDS:
            continue
        page, box = r.get("page"), r.get("box_2d")
        if type(page) is not int or not 1 <= page <= count or not isinstance(box,list) or len(box)!=4:
            continue
        if not all(type(v) is int and 0 <= v <= 1000 for v in box):
            continue
        top,left,bottom,right = box
        if 0 < bottom-top <= 200 and 0 < right-left <= 650:
            key=r["field"]
            result[key] = (page,(left,top,right,bottom)) if key not in result else None
    return {k:v for k,v in result.items() if v}


def pixels(page, rect):
    return tuple(round(v*size*220/72000) for v,size in zip(rect,(page.rect.width,page.rect.height)*2))


def ocr_ids(tsv):
    """Keep NIP digits and heading coordinates, without storing full OCR text."""
    rows={}
    for line in tsv.splitlines():
        cells=line.split("\t",11)
        if len(cells)==12 and cells[0]=="5" and cells[11].strip():
            x,y,w,h=map(int,cells[6:10])
            rows.setdefault(tuple(cells[1:5]),[]).append((cells[11],x,y,x+w,y+h))
    ids=[]
    labels=[]
    for words in rows.values():
        for i,(token,x,y,right,bottom) in enumerate(words):
            label=token.lower().strip(" :|.")
            if label in ("sprzedawca","seller","nabywca","buyer"):
                labels.append(("buyer" if label in ("nabywca","buyer") else "seller",x,y,right,bottom))
            value=""
            for word in words[i:i+5]:
                part=re.sub(r"^(?:NIP:?)?(?:PL)?","",word[0].upper()).strip(" :.,|")
                # Tesseract sometimes joins a label and its ten digits into one token.
                embedded=re.fullmatch(r"[^0-9]{1,12}([0-9]{10})",part)
                if embedded and not value:
                    part=embedded[1]
                if not re.fullmatch(r"[0-9]+(?:[.-][0-9]+)*-?",part):
                    break
                value+=part.replace("-","").replace(".","")
                if len(value)>=10:
                    try:
                        ids.append((nip(value),(x,y,word[3],word[4])))
                    except ValueError:
                        pass
                    break
    return ids,labels


def role_hit(role, rect, ids, labels):
    """Anchor a number to a nearby party heading, including stacked columns."""
    x,y,x2,y2=rect
    height=max(12,y2-y)
    hits=[]
    for value,box in ids:
        a,b,c,d=box
        if abs(b+d-y-y2)>5*height or min(c,x2)<=max(a,x):
            continue
        nearby=[entry for entry in labels if -height <= b-entry[2] <= 13*height
                and a-12*height<=entry[1]<=a+height]
        head=min(nearby,key=lambda h:abs(a-h[1])+abs(b-h[2])) if nearby else None
        if head and head[0]!=role:
            continue
        hits.append((value,box,head))
    if len(hits)==1:
        return hits[0]


def labelled_hit(role, readings):
    # Missing model region: only accept a unique number under the correct OCR heading.
    found=[]
    for page,(ids,labels) in readings.items():
        for _,box in ids:
            hit=role_hit(role,box,ids,labels)
            if hit and hit[2]:
                found.append((page,hit))
    return found[0] if len(found)==1 else (0,None)


def fragment(page, box, heading=None):
    """Render the original region at higher resolution; include nearby labels."""
    x,y,x2,y2=box
    h=max(15,y2-y)
    left,top=x-6*h,y-3*h
    if heading:
        left=min(left,heading[1]-h)
        top=min(top,heading[2]-h)
    rect=intake.pdf.Rect(left,top,x2+3*h,y2+2*h)*(72/220) & page.rect
    require(not rect.is_empty and rect.get_area()<page.rect.get_area()*.35,"size")
    scale=min(10,1900/max(rect.width,rect.height))
    require(scale>220/72,"size")
    pix=page.get_pixmap(matrix=intake.pdf.Matrix(scale,scale),clip=rect,colorspace=intake.pdf.csGRAY)
    with intake.pdf.open() as out:
        dest=out.new_page(width=pix.width/2,height=pix.height/2)
        dest.insert_image(dest.rect,stream=pix.tobytes("png"))
        return out.tobytes(no_new_id=True,deflate=True)


def norm(key,value):
    try:
        return recheck.normalized(key,value)
    except (ValueError,TypeError):
        return None


def retry(client,company,digest,key,data):
    r=client.edge("crop",firm=company["id"],document=digest,field=key,
                  pdf=base64.b64encode(data).decode("ascii"))
    candidate=r["candidate"]
    require(candidate.get("finishReason")=="STOP","review")
    text="".join(p.get("text","") for p in candidate["content"]["parts"] if not p.get("thought"))
    from .gemini import _unique
    obj=json.loads(text,object_pairs_hook=_unique)
    require(isinstance(obj,dict) and set(obj)=={"value"},"review")
    return norm(key,obj["value"])


def verify(client,company,digest,source,regions,result,reference=None):
    fields=result["fields"]
    check=result["issueCheck"]
    evidence=fields["ocrEvidence"]
    review=fields["ocrReview"]
    readings=result.pop("idPages",{})
    confirmed={}
    audit=result["retries"]={}
    stopped=False
    with intake.pdf.open(stream=source,filetype="pdf") as doc:
        locations=boxes(regions,len(doc))
        for key in FIELDS:
            first=norm(key,fields.get(key))
            hits=evidence[key]
            location=locations.get(key)
            heading=None
            if location:
                n,rect=location
                box=pixels(doc[n-1],rect)
            elif hits:
                n,box=hits[0]["page"],hits[0]["box"]
            else:
                n,box=0,None
            if key in ROLES:
                if box:
                    hit=role_hit(key,box,*readings.get(n,([],[])))
                else:
                    n,hit=labelled_hit(key,readings)
                if not fields.get(key) and not location and not hits and key=="buyer" and not hit:
                    continue
                if hit:
                    value,box,heading=hit
                    if not any(h["value"]==value for h in hits):
                        hits.append(dict(page=n,value=value,box=box,region=True))
                if not hits or not first or any(h["value"]!=first for h in hits):
                    if key not in review:
                        review.append(key)
            if key not in review or not box:
                continue
            values={norm(key,h["value"]) for h in hits}
            if key=="issue":
                values.update(check["local"])
            if stopped or len(audit)>=4:
                continue
            audit[key]="unconfirmed"
            try:
                crop=fragment(doc[n-1],box,heading)
                if not values:
                    with intake.pdf.open(stream=crop,filetype="pdf") as part:
                        png=part[0].get_pixmap(matrix=intake.pdf.Matrix(2,2),colorspace=intake.pdf.csGRAY).tobytes("png")
                    tsv=intake.tesseract(png,tsv=True)
                    if key in ROLES:
                        values={v for v,_ in ocr_ids(tsv)[0]}
                    else:
                        values={v for v,_ in recheck.locate(tsv)[key] if v is not None}
                value=retry(client,company,digest,key,crop)
            except (OSError,http.client.HTTPException,ValueError,KeyError,IndexError,TypeError,AttributeError,RuntimeError,subprocess.SubprocessError) as exc:
                audit[key]="failed"
                if str(exc) in ("role","limit","login","uncertain","missing_key") or isinstance(exc,(OSError,http.client.HTTPException)):
                    stopped=True
                continue
            if value is None or values!={value} or (key=="issue" and check.get("ambiguous")):
                continue
            if key in ROLES:
                other=norm("buyer" if key=="seller" else "seller",fields.get("buyer" if key=="seller" else "seller"))
                if value==other or company.get("nip") not in (value,other):
                    continue
                if not hits:
                    # An isolated ten-digit string cannot establish which party it belongs to.
                    continue
                if value!=first and not heading and not any("region" not in h for h in hits):
                    continue
                if reference and value!=company.get("nip") and len(reference[1].get(value,[]))>1:
                    continue
            if key=="currency" and not re.fullmatch("[A-Z]{3}",value):
                continue
            confirmed[key]=str(value)
    if any(k in confirmed for k in ("net","vat","gross","currency")):
        try:
            validate.reconcile(dict(fields,**confirmed))
        except (ValueError,TypeError,KeyError,ArithmeticError):
            for key in ("net","vat","gross","currency"):
                confirmed.pop(key,None)
    for key,value in confirmed.items():
        fields[key]=value
        audit[key]="confirmed"
        review[:]=[k for k in review if k!=key]
        if key=="issue":
            check.update(confirmed=True,local=[value])
    check["cropConfirmed"]=list(confirmed)
    if "issue" in audit and "issue" not in confirmed:
        check["ambiguous"]=True
    result["status"]="review" if review else "ok"
    return result
