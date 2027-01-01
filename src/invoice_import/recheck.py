"""Independent OCR comparison for a single Polish invoice page."""
import subprocess
import json
import re

from . import gemini, intake
from .domain import clean_text, identifier, nip, require
from .validate import amount, normalize_number

LABELS = {
    "issue": r"\b(?:dnia|data wystawienia(?: faktury)?|issue date)\s*:?\s*$",
    "number": r"\b(?:faktura(?: vat)? (?:nr|numer)|numer faktury|invoice no)\.?\s*:?\s*$",
    "seller": r"\b(?:sprzedawca|seller)\s*:?\s*(?:nip)?\s*:?\s*$",
    "buyer": r"\b(?:nabywca|buyer)\s*:?\s*(?:nip)?\s*:?\s*$",
    "net": r"^(?:razem |suma |wartość )?netto\s*:?\s*$",
    "vat": r"^(?:razem |suma |kwota )?vat(?: \d+%)?\s*:?\s*$",
    "gross": r"^(?:razem |suma |wartość )?brutto\s*:?\s*$",
    "currency": r"\b(?:waluta|currency)\s*:?\s*$",
}


def normalized(field, value):
    require(isinstance(value, str) and 0 < len(value.strip()) <= 128 and clean_text(value).isprintable())
    value = value.strip()
    if field == "number":
        return compact_number(value)
    if field == "issue":
        return intake.issue_iso(value)
    if field in ("seller", "buyer"):
        return nip(value)
    if field in ("net", "vat", "gross"):
        return amount(normalize_number(value))
    if field == "currency" and value.upper() in ("ZŁ", "ZL"):
        return "PLN"
    return value.upper()


def compact_number(value):
    return identifier(value).upper()


PAYMENT_LABEL = re.compile(r"\b(?:termin p[łl]atno[śs]ci|payment (?:due )?date|due date)\b",re.I)


def page_dates(lines, page):
    """Use labelled dates first, then a single place/date in the invoice masthead."""
    dates=set()
    header=set()
    for i,line in enumerate(lines):
        label=re.search(r"\b(?:d[ao]t[ao] wystawienia(?: faktury)?|issue date|date of issue)\s*:?\s*",line,re.I)
        if label:
            tail=PAYMENT_LABEL.split(line[label.end():], maxsplit=1)[0]
            # KSeF can print a legal citation, issue date and supply date in one line.
            tail=re.split(r"\b(?:data|termin płatności|payment date|sale date)\b",tail,flags=re.I)[0]
            direct=re.search(r":\s*(\d{4}[./-]\d{2}[./-]\d{2}|\d{2}[./-]\d{2}[./-]\d{4})\s*$",tail)
            if direct:
                dates.add(intake.issue_iso(direct[1]))
                continue
            inline=re.match(r"(\d{4}[./-]\d{2}[./-]\d{2}|\d{2}[./-]\d{2}[./-]\d{4})\b",tail)
            if inline:
                dates.add(intake.issue_iso(inline[1]))
                continue
            following = lines[i+1] if i+1<len(lines) and not PAYMENT_LABEL.search(line) else ""
            for text in (tail, following):
                if PAYMENT_LABEL.search(text):
                    continue
                hits=re.findall(r"\b(?:\d{4}[./-]\d{2}[./-]\d{2}|\d{2}[./-]\d{2}[./-]\d{4}|\d{1,2}\s+[a-ząćęłńóśźż]+\s+\d{4})\b",text,re.I)
                if hits and not re.search(r"sprzedaży|płatności|dostawy|payment|termin|sale date",text,re.I):
                    dates.update(intake.issue_iso(h) for h in hits)
                    break
        if i<6 and not PAYMENT_LABEL.search(line) and re.search(r"\b[A-ZŁŚŻŹĆÓĘĄŃ][a-ząćęłńóśźż]+,\s*\d{4}-\d\d-\d\d\s*$",line):
            header.add(intake.issue_iso(line.strip()[-10:]))
    if not dates:
        rect=page.rect
        rect.x0+=rect.width*.5
        rect.y1=rect.y0+rect.height*.35
        if rect.get_area()*(300/72)**2<8000000:
            text=intake.tesseract(page.get_pixmap(clip=rect,dpi=300,colorspace=intake.pdf.csGRAY).tobytes("png"))
            dates.update(intake.issue_iso(s) for s in re.findall(
                intake.ISSUE_DATE,text,re.I))
    return dates or header


def number_retry(page,box,expected):
    # Re-read the number itself at another resolution, never substitute lookalikes.
    x,y,x2,y2=box
    margin=max(4,(y2-y)//4)
    rect=intake.pdf.Rect(x-margin,y-margin,x2+margin,y2+margin)*(72/220)
    for dpi in (180,360,480):
        if rect.get_area()*(dpi/72)**2>3000000:
            continue
        png=page.get_pixmap(clip=rect,dpi=dpi,colorspace=intake.pdf.csGRAY).tobytes("png")
        if compact_number(intake.tesseract(png,psm=7).strip(" \n:|"))==expected:
            return True
    return False


def prepare_items(fields):
    """Preserve text-only continuation lines, never supply missing amounts."""
    rows=[]
    for row in fields.get("items",[]):
        if (rows and row.get("description","").strip()
                and not any(row.get(k) for k in ("quantity","unit","unitPrice","net","vat","gross"))
                and row.get("rate") in ("",rows[-1].get("rate"))):
            rows[-1]["description"]+=" · "+row["description"].strip()
        else:
            rows.append(dict(row))
    if len(rows)<len(fields.get("items",[])):
        from .validate import reconcile
        try:
            reconcile(dict(fields,items=rows))
        except (ValueError,TypeError):
            return
        fields["items"]=rows


# Only an explicitly labelled delivery date or the end of a labelled period.
OPERATION = re.compile(
    r"\b(?:data dokonania lub zakończenia dostawy towarów lub wykonania usługi"
    r"|data zakończenia dostawy/usługi|data sprzedaży|date of supply)\s*:?\s*"
    r"(?:od\s+(" + intake.DATE_TEXT + r")\s+do\s+)?(" + intake.DATE_TEXT + r")\b", re.I)


def read_ocr(data, request):
    """Overlap OCR with locate, retaining TSV only within this invoice."""
    pages = {}
    try:
        with intake.pdf.open(stream=data, filetype="pdf") as src:
            for n, page in enumerate(src, 1):
                if request.done():
                    break
                pages[n] = intake.tesseract(intake.image(page), tsv=True)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        # The regular evidence check will handle the missing page conservatively.
        pass
    return pages


def check_issue(data, result, *, pages=None):
    """Compare explicitly labelled issue dates without another model call."""
    if result["status"] != "ok":
        return result
    fields=result["fields"]
    fields.pop("ocrPrintedVat",None)
    prepare_items(fields)
    dates = set()
    labelled = set()
    operations = set()
    ambiguous = False
    printed_ids=set()
    evidence = {k:[] for k in LABELS}
    try:
        with intake.pdf.open(stream=data, filetype="pdf") as src:
            for n,page in enumerate(src,1):
                tsv = pages.pop(n) if pages and n in pages else intake.tesseract(intake.image(page),tsv=True)
                if "idPages" in result:
                    from .regions import ocr_ids
                    result["idPages"][n]=ocr_ids(tsv)
                for k,values in locate(tsv).items():
                    for value,box in values:
                        if value is not None:
                            if k=="number" and fields.get("number"):
                                expected=compact_number(fields["number"])
                                if value!=expected and number_retry(page,box,expected):
                                    value=expected
                            evidence[k].append(dict(page=n,value=str(value),box=box))
                            if k=="issue":
                                dates.add(str(value))
                lines = {}
                for line in tsv.splitlines():
                    cells = line.split("\t",11)
                    if len(cells)==12 and cells[0]=="5":
                        lines.setdefault(tuple(cells[1:5]),[]).append(cells[11])
                text_lines=[" ".join(words) for words in lines.values()]
                for line in text_lines:
                    for value in re.findall(r"(?<!\d)\d(?:[ .-]?\d){9}(?!\d)",line):
                        try:
                            printed_ids.add(nip(value))
                        except ValueError:
                            pass
                if any(re.search(r"\bduplikat\b",s,re.I) for s in text_lines):
                    fields["duplicateMark"]=True

                # A header date or a bare "dnia" can corroborate Gemini, never replace it.
                text = "\n".join(text_lines)
                # In a two-column KSeF header the currency label can interrupt a wrapped period.
                header = re.sub(r"\bkod waluty\s*:\s*[A-Z]{3}\b", "", " ".join(text_lines), flags=re.I)
                header = " ".join(header.split())
                # The generic KSeF list of legal alternatives alone is not evidence.
                if re.search(r"\bzwolnienie (?:podmiotowe|ze względu na nieprzekroczenie limitu obrotu)"
                             r"(?: zg\.? z| zgodnie z| na podstawie)? \(?art\.? 113 ust\.? (?:1|9)\b", header, re.I):
                    fields["ocrTurnoverExemption"] = True
                for first, last in OPERATION.findall(header):
                    try:
                        end = intake.issue_iso(last)
                        operations.add(end if not first or intake.issue_iso(first) <= end else None)
                    except ValueError:
                        operations.add(None)
                row = intake.fields(text)
                if row.get("issue"):
                    dates.add(row["issue"])
                    labelled.add(row["issue"])
                elif n == 1 and not dates:
                    dates.update(page_dates(text_lines, page))
                if {"invalid_date","multiple_issue"} & set(row["issues"]):
                    ambiguous=True
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
        ambiguous=True
    review=[]
    if (not ambiguous and not fields.get("operation") and len(operations) == 1
            and None not in operations and fields.get("kind") == "invoice"):
        fields["operation"] = next(iter(operations))
        fields["ocrOperation"] = True
    if operations and not fields.get("operation"):
        review.append("operation")
    if fields.get("duplicateMark"):
        review.append("duplicate_candidate")
    for field,hits in evidence.items():
        if field == "issue" or not hits:
            continue
        try:
            expected = normalized(field,result["fields"].get(field,""))
            if {normalized(field,h["value"]) for h in hits}=={expected}:
                continue
        except ValueError:
            pass
        review.append(field)
    model = result["fields"]["issue"]
    try:
        value = intake.issue_iso(model)
    except ValueError:
        value = ""
    # A missing read is different from a conflicting date, even in a malformed string.
    ocr_only = (not value and not ambiguous and len(labelled) == 1 and dates == labelled
                and not re.search(r"\d", model))
    if ocr_only:
        value = next(iter(labelled))
    confirmed = bool(value and not ambiguous and dates == {value})
    if not confirmed:
        review.append("issue")
    result["fields"]["ocrEvidence"]=evidence
    result["fields"]["ocrReview"]=review
    result["issueCheck"] = dict(model=model, ocrOnly=ocr_only, labelled=sorted(labelled), local=sorted(dates), printed_ids=sorted(printed_ids), ambiguous=ambiguous, confirmed=confirmed)
    result["fields"]["issue"] = value
    if not confirmed or review:
        result["status"] = "review"
    return result


def locate(tsv):
    lines = {}
    for line in tsv.splitlines():
        cells = line.split("\t", 11)
        if len(cells) == 12 and cells[0] == "5" and cells[11].strip():
            x, y, w, h = map(int, cells[6:10])
            lines.setdefault(tuple(cells[1:5]), []).append((cells[11], x, y, x+w, y+h))
    matches = {k: [] for k in LABELS}
    for words in lines.values():
        for i, (token, x, y, right, bottom) in enumerate(words):
            prefix = " ".join(w[0] for w in words[:i]).lower()
            if token.upper() in ("PLN", "ZŁ", "ZL", "EUR", "USD") and re.match(r"^(?:netto|vat|brutto)\b", prefix):
                matches["currency"].append((normalized("currency", token), (x, y, right, bottom)))
            for field, pattern in LABELS.items():
                if not re.search(pattern, prefix) or token in (":", "-") or (field == "vat" and token.endswith("%")):
                    continue
                if field=="issue" and re.search(r"\bdnia\s*:?\s*$",prefix) and re.search(
                        r"termin|płatno|zapłat|sprzeda|dostaw|do dnia|umow|z dnia|przelew",prefix):
                    continue
                if field=="currency" and not re.fullmatch(r"[A-Z]{3}|ZŁ|ZL",token.upper()):
                    continue
                if field in ("net", "vat", "gross"):
                    # A split thousands group is a single amount. Never use a partial prefix.
                    tail = " ".join(w[0] for w in words[i:])
                    printed = re.fullmatch(r"(.+?)(?: +(?:[A-Za-z]{3}|ZŁ|ZL|€|£|₴))?", tail, re.I)
                    if not printed:
                        continue
                    token = printed[1]
                    right = words[-1][3]
                if field=="number":
                    tail=" ".join(w[0] for w in words[i:])
                    m=re.match(r"[^\s/]+(?:\s*/\s*[^\s/]+)*",tail)
                    if m:
                        token=m[0]
                        right=words[i+len(token.split())-1][3]
                try:
                    value = normalized(field, token)
                except ValueError:
                    value = None
                # Include the last label for context, but no adjacent line.
                prev = words[i-1]
                box = (max(0, prev[1]-8), max(0, min(y, prev[2])-7),
                       right+8, max(bottom, prev[4])+4)
                if field=="number":
                    box=(x,y,right,bottom)
                matches[field].append((value, box))
    if len(matches["currency"]) > 1 and all(v == "PLN" for v, _ in matches["currency"]):
        matches["currency"] = matches["currency"][:1]
    return matches


def _decode(field, text):
    obj = json.loads(text, object_pairs_hook=gemini._unique)
    require(isinstance(obj, dict) and set(obj) == {field})
    normalized(field, obj[field])
    return obj


def crop(page, box):
    rect = (intake.pdf.Rect(box) * (72/220)) & page.rect
    require(not rect.is_empty)
    scale = min(18, 1520 / max(rect.width, rect.height))
    require(scale > 220/72)
    png = page.get_pixmap(matrix=intake.pdf.Matrix(scale, scale), clip=rect,
                          colorspace=intake.pdf.csGRAY).tobytes("png")
    require(len(png) <= 500_000)
    return png


def verify_page(ledger, page, first, *, send=gemini._request):
    """Check a previously recognized page. Keep original values and all exceptions."""
    result = dict(original=first.copy(), fields=first.copy(), review=[], evidence={}, micro_usd=0)
    try:
        require(page.rotation == 0)
        matches = locate(intake.tesseract(intake.image(page), tsv=True))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        result["review"].append("ocr_unavailable")
        return result
    for field, hits in matches.items():
        event = result["evidence"][field] = {}
        if len(hits) != 1 or hits[0][0] is None:
            event["status"] = "missing_or_ambiguous"
            result["review"].append(field)
            continue
        value, box = hits[0]
        event.update(ocr=str(value), box=box)
        if normalized(field, first[field]) == value:
            event["status"] = "match"
            continue
        try:
            png = crop(page, box)
            payload = gemini.crop_payload(field, png)
            key = gemini.MODEL.encode() + b":" + field.encode() + b":" + png
            retry = gemini._attempt(ledger, "crop", key, payload,
                                    lambda text: _decode(field, text), send)
            result["micro_usd"] += retry["micro_usd"]
            event.update(attempt=retry["id"], status=retry["status"])
            if retry["status"] == "ok":
                event["retry"] = retry["fields"][field]
                if normalized(field, event["retry"]) == value:
                    result["fields"][field] = str(value)
                    event["status"] = "confirmed"
                    continue
                event["status"] = "disagreement"
        except (ValueError, RuntimeError):
            event["status"] = "limit_or_crop_error"
        result["review"].append(field)
    try:
        gemini.parse(json.dumps(result["fields"]))
    except ValueError:
        for event in result["evidence"].values():
            if event["status"] == "confirmed":
                event["status"] = "rolled_back"
        result["fields"] = first.copy()
        result["review"].append("inconsistent_result")
    return result


def verify_png(ledger, data, first, *, send):
    with intake.pdf.open(stream=data, filetype="png") as src:
        with intake.pdf.open(stream=src.convert_to_pdf(), filetype="pdf") as doc:
            return verify_page(ledger, doc[0], first, send=send)