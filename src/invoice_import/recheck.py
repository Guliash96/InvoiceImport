"""Independent OCR comparison for a single Polish invoice page."""
import subprocess
import json
import re

from . import gemini, intake
from .domain import nip, require
from .validate import amount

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
    require(isinstance(value, str) and 0 < len(value.strip()) <= 128 and value.isprintable())
    value = value.strip()
    if field == "issue":
        return intake.issue_iso(value)
    if field in ("seller", "buyer"):
        return nip(value)
    if field in ("net", "vat", "gross"):
        return amount(value.replace(",", "."))
    if field == "currency" and value.upper() in ("ZŁ", "ZL"):
        return "PLN"
    return value.upper()


def check_issue(data, result):
    """Compare explicitly labelled issue dates without another model call."""
    if result["status"] != "ok":
        return result
    dates = set()
    ambiguous = False
    evidence = {k:[] for k in LABELS}
    try:
        with intake.pdf.open(stream=data, filetype="pdf") as src:
            for n,page in enumerate(src,1):
                tsv = intake.tesseract(intake.image(page),tsv=True)
                for k,values in locate(tsv).items():
                    for value,box in values:
                        if value is not None:
                            evidence[k].append(dict(page=n,value=str(value),box=box))
                            if k=="issue":
                                dates.add(str(value))
                lines = {}
                for line in tsv.splitlines():
                    cells = line.split("\t",11)
                    if len(cells)==12 and cells[0]=="5":
                        lines.setdefault(tuple(cells[1:5]),[]).append(cells[11])
                row = intake.fields("\n".join(" ".join(words) for words in lines.values()))
                if row.get("issue"):
                    dates.add(row["issue"])
                if {"invalid_date","multiple_issue"} & set(row["issues"]):
                    ambiguous=True
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
        ambiguous=True
    review=[]
    person_buyer = (not (result["fields"].get("buyer") or "").strip()
                    and bool((result["fields"].get("buyerName") or "").strip()))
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
    confirmed = bool(value and not ambiguous and dates == {value})
    if not confirmed:
        review.append("issue")
    result["fields"]["ocrEvidence"]=evidence
    result["fields"]["ocrReview"]=review
    result["issueCheck"] = dict(model=model, local=sorted(dates), confirmed=confirmed)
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
            if token.upper() in ("PLN", "ZŁ", "ZL", "EUR", "USD") and re.match(r"^(?:netto|vat|brutto|razem do zapłaty)\b", prefix):
                matches["currency"].append((normalized("currency", token), (x, y, right, bottom)))
            for field, pattern in LABELS.items():
                if not re.search(pattern, prefix) or token in (":", "-") or (field == "vat" and token.endswith("%")):
                    continue
                try:
                    value = normalized(field, token)
                except ValueError:
                    value = None
                # Include the last label for context, but no adjacent line.
                prev = words[i-1]
                box = (max(0, prev[1]-8), max(0, min(y, prev[2])-7),
                       right+8, max(bottom, prev[4])+4)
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