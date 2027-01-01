"""Manual folder intake. Source files are read-only, output belongs to one run."""
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import pymupdf as pdf

from .domain import identifier, ksef_key, nip, require

ROUTES = ("purchase", "sale", "correction", "proforma", "statement", "other",
          "duplicate", "review", "txt")
PROFORMA = r"pro[\s-]*forma"
CORRECTION = r"faktura\s+(?:vat\s+)?koryguj[ąa]ca|korekta"
ADVANCE = r"faktura\s+(?:vat\s+)?zaliczkowa"
TYPES = (("correction", CORRECTION), ("proforma", PROFORMA), ("advance", ADVANCE),
         ("statement", r"wyci[ąa]g bankowy"), ("invoice", r"faktura|invoice"))
# Match document headers, not references to an advance or a pro forma in the body.
HEADER = (rf"(?:{ADVANCE}|{CORRECTION}|faktura\s+(?:vat\s+)?{PROFORMA}|"
          rf"{PROFORMA}(?:\s+invoice)?|faktura(?:\s+(?:vat|sprzeda[żz]owa))?|invoice)")


def _write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    Path(tmp.name).replace(path)


def image(page, dpi=220):
    require(page.rect.get_area() * (dpi / 72)**2 <= 22_000_000, "page_size")
    return page.get_pixmap(dpi=dpi, colorspace=pdf.csGRAY).tobytes("png")


def tesseract(png, *, tsv=False, psm=6):
    import sys, os
    bundle = Path(getattr(sys,"_MEIPASS","."))/"ocr"
    exe = bundle/"tesseract.exe" if getattr(sys,"frozen",False) else Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    env = os.environ.copy()
    if getattr(sys,"frozen",False):
        env["TESSDATA_PREFIX"] = str(bundle/"tessdata")
    job = subprocess.run([exe, "stdin", "stdout", "-l", "pol+eng", "--psm", str(psm), "tsv" if tsv else "txt"],
                         input=png, env=env, capture_output=True, check=True, timeout=45,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return job.stdout.decode("utf-8")


MONTHS = {}
for names in (
    "stycznia lutego marca kwietnia maja czerwca lipca sierpnia września października listopada grudnia",
    "styczeń luty marzec kwiecień maj czerwiec lipiec sierpień wrzesień październik listopad grudzień",
    "sty lut mar kwi maj cze lip sie wrz paź lis gru",
    "stycz lut mar kw maj czerw lip sierp wrz paz list grud",
    "січня лютого березня квітня травня червня липня серпня вересня жовтня листопада грудня",
    "січень лютий березень квітень травень червень липень серпень вересень жовтень листопад грудень",
    "січ лют бер кві тра чер лип сер вер жов лис гру",
    "січ лют бер квіт трав черв лип серп вер жовт лист груд",
    "january february march april may june july august september october november december",
    "jan feb mar apr may jun jul aug sep oct nov dec",
):
    MONTHS.update({word: n for n, word in enumerate(names.split(), 1)})
MONTHS.update(sept=9, wrzesnia=9, pazdziernika=10)
MONTH = r"(?:" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?"
SEP = r"(?:[ \t]*[./‐‑–-][ \t]*|[ \t]+)"
DAY = r"\d{1,2}(?:st|nd|rd|th)?"
DATE_TEXT = (rf"(?:\d{{4}}{SEP}\d{{1,2}}{SEP}\d{{1,2}}"
             rf"|\d{{1,2}}{SEP}(?:\d{{1,2}}|{MONTH}){SEP}\d{{4}}"
             rf"|{MONTH} +{DAY},? +\d{{4}})")


def issue_iso(value):
    text = " ".join(value.casefold().split())
    require(re.fullmatch(DATE_TEXT + r"(?: *(?:р|r|roku|року)\.?)?"
                         r"(?:(?:t|,? +)(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:[.,]\d+)?)?"
                         r"(?: *[ap]m|z|[+-]\d\d:?\d\d)?)?", text), "invalid_date")
    raw = re.match(DATE_TEXT, text)[0]
    a, b, c = re.split(SEP, re.sub(r"(?<=[^\d\s])\.(?= )", "", raw.replace(",", "")))
    if len(a) == 4 and a.isdigit():
        return date(int(a), int(b), int(c)).isoformat()
    if a.rstrip(".") in MONTHS:
        a, b = re.sub(r"(?:st|nd|rd|th)$", "", b), a
    month = int(b) if b.isdigit() else MONTHS.get(b.rstrip("."), 0)
    return date(int(c), month, int(a)).isoformat()


ISSUE_LABEL = (r"\b(?:data wystawienia(?: faktury)?|issue date|date of issue|invoice date|дата виставлення(?: рахунку)?)"
               r"(?:\s*,?\s*z\s+zastrze[żz]eniem\s+art\.?\s*106na\s+ust\.?\s*1\s+ustawy)?")
ISSUE_DATE = ISSUE_LABEL + r"[ \t]*:?[ \t]*(?:\n[ \t]*)?(" + DATE_TEXT + r")(?=\b|t\d\d:)"


def fields(text):
    original_text = text
    text = re.sub(r"[^\S\n]+", " ", text.strip().lower())
    # KSeF printouts have a bare page counter and several "Faktura ..." body labels.
    ksef = "krajowy system e-faktur" in text and "numer faktury:" in text
    headings = re.findall(r"(?m)^[ \t]*("+HEADER+r")(?=\s|:|$)", text)
    if len(headings)>1 and headings[0].startswith("faktura"):
        # A repair description ("korekta naciągu ...") is not a second invoice title.
        headings=re.findall(r"(?m)^[ \t]*(?!korekta (?:naci[ąa]gu|ustawienia|geometrii|ciśnienia)\b)("+HEADER+r")(?=\s|:|$)", text)
    if ksef:
        headings = re.findall(r"(?m)^\s*(faktura (?:podstawowa|zaliczkowa|korygująca|rozliczeniowa))\s*$", text)
    title = headings[0] if headings else text
    result = {"kind": next((k for k, rule in TYPES if re.search(rule, title)), "other")}
    issues = ["multiple_documents"] if len(headings)>1 else []
    patterns = {
        "number": (rf"(?:{HEADER}|numer faktury) *(?:(?:nr\.?|no\.?|:) *:? *([a-z0-9][a-z0-9./_-]*)"
                   r"| +(?!(?:nr|no|vat|pro|koryguj|zaliczk|sprzeda|podstaw|rozlicz)\b)([a-z0-9]*[0-9][a-z0-9./_-]*))"),
        "seller": r"(?:sprzedawca|seller) *:? *(?:nip *:?)? *((?:pl *)?[0-9 .-]+)",
        "buyer": r"(?:nabywca|buyer) *:? *(?:nip *:?)? *((?:pl *)?[0-9 .-]+)",
        "part": r"(?:strona|page|str\.) *:? *(\d{1,4}) *(?:/|z|of) *(\d{1,4})\b",
        "issue": ISSUE_DATE,
    }
    codes = set(re.findall(r"\b[a-z0-9]{10} *[-‐‑] *[0-9]{8} *[-‐‑] *[a-z0-9]{12} *[-‐‑] *[a-z0-9]{2}\b",text))
    codes = {ksef_key(code) for code in codes}
    if len(codes) > 1:
        issues.append("multiple_ksef")
    if len(codes)==1:
        result["ksef"] = ksef_key(next(iter(codes)))
    if ksef:
        for role,section in (("seller","sprzedawca"),("buyer","nabywca")):
            chunk = re.search(r"(?ims)^\s*"+section+r"\s*\n(.*?)(?=\n\s*(?:sprzedawca|nabywca|przedmiot faktury)\s*\n|\Z)",original_text)
            if chunk:
                name = re.search(r"(?im)^\s*(?:nazwa|imię i nazwisko)\s*:\s*([^\n]+)",chunk[1])
                if name:
                    result[role+"Name"] = name[1].strip()[:200]
        patterns["number"] = r"numer faktury:\s*([^\n]+)"
        for role, label in (("seller","sprzedawca"),("buyer","nabywca")):
            patterns[role] = rf"(?m)^{label}\s*(?:prefiks vat:\s*pl\s*)?nip:\s*(\d{{10}})\b"
    if (ksef or "ksef" in text) and re.search(r"\n *\d{1,4} z \d{1,4}$",text):
        if not headings and not ksef:
            result["kind"] = "other"
        patterns["part"] = r"(?:^|\n) *(\d{1,4}) z (\d{1,4})$"
    for key, pattern in patterns.items():
        found = re.findall(pattern, text)
        if key == "issue":
            try:
                found = list(dict.fromkeys(issue_iso(v) for v in found))
            except ValueError:
                issues.append("invalid_date")
                continue
            # Multiple unlabelled date values beside one label are not a unique issue date.
            if re.search(ISSUE_DATE + r"[ \t,;|/-]+" + DATE_TEXT + r"\b", text):
                issues.append("multiple_issue")
                continue
        if len(found) > 1:
            issues.append("multiple_" + key)
        elif found:
            try:
                value = found[0]
                if key == "part":
                    value = list(map(int, value))
                else:
                    if isinstance(value, tuple):
                        value = next((v for v in value if v), "")
                    if key == "number":
                        value = identifier(value)
                    if key in ("seller", "buyer"):
                        value = nip(value)
                result[key] = value
            except ValueError:
                issues.append("invalid_" + key)
    if not text:
        issues.append("empty")
    if result.get("issue"):
        try:
            result["issue"] = issue_iso(result["issue"])
        except ValueError:
            result.pop("issue")
            issues.append("invalid_date")
    if "part" not in result and re.search(r"\b(?:strona|page)\b", text):
        # Standalone page 1 with a closing VAT table, not a 1/2 or continuation.
        markers=re.findall(r"(?m)^.*\b(?:strona|page)\b.*$",text)
        closed=(len(markers)==1 and re.fullmatch(r"\s*(?:strona|page)\s*:?\s*1\s*",markers[0])
                and re.search(r"(?m)netto.*vat.*brutto",text)
                and any(len(re.findall(r"\d+[.,]\d{2}\b",s))>=3 for s in text.splitlines() if s.strip().startswith("razem"))
                and not re.search(r"do przeniesienia|ciąg dalszy|continued|przeniesiono",text))
        if not closed:
            issues.append("pagination")
    if not headings and re.search(r"(?m)^przyczyna korekty\s*:", text):
        result["correctionContinuation"] = True
    return dict(result, issues=issues)


def read_page(page, ocr):
    text = page.get_text().strip()
    method = "text"
    detected = fields(text)
    if not text or (page.get_images() and not detected.get("number") and detected["kind"]!="proforma"):
        method = "ocr"
        text = ocr(image(page))
    result = detected if method=="text" else fields(text)
    if page.cropbox != page.mediabox:
        result["issues"].append("crop")
    return dict(result, method=method)


def split(pages, starts=None):
    if starts is not None:
        require(starts and starts[0] == 1 and starts == sorted(set(starts))
                and all(type(i) is int and i <= len(pages) for i in starts), "invalid split")
    groups = []
    for index, page in enumerate(pages, 1):
        part = page.get("part")
        if starts is not None:
            new = index in starts
        else:
            new = not (groups and part and part[0] > 1
                       and pages[index-2].get("part") == [part[0]-1, part[1]]
                       and len(groups[-1]) == part[0]-1)
        if new and starts is None and groups and not part and page.get("correctionContinuation"):
            if pages[groups[-1][0]-1].get("kind") == "correction":
                new = False
        if new and starts is None and groups and not part and not page["issues"]:
            first=pages[groups[-1][0]-1]
            if (page.get("ksef") and page["ksef"]==first.get("ksef") and
                    not any(first.get(k) and page.get(k) and page[k]!=first[k] for k in ("seller","buyer","number","issue"))):
                new=False
        if new:
            groups.append([])
        groups[-1].append(index)
    return groups


def classify(pages, owner):
    errors = [e for p in pages for e in p["issues"]]
    info = {}
    for i, p in enumerate(pages, 1):
        if p.get("part", [1, 1]) != [i, len(pages)] and not (not p.get("part") and p.get("ksef") and all(x.get("ksef")==p["ksef"] for x in pages)):
            errors.append("pagination")
        for key in ("kind", "number", "seller", "buyer", "issue","ksef","sellerName","buyerName"):
            if key not in p or (key == "kind" and i > 1 and p[key] == "other"):
                continue
            if info.setdefault(key, p[key]) != p[key]:
                errors.append("conflict_" + key)
    if any(e in errors for e in ("conflict_seller","conflict_buyer","multiple_documents")):
        info.pop("seller",None)
        info.pop("buyer",None)
    kind = info.get("kind", "other")
    route = kind
    if kind in ("invoice", "advance", "correction"):
        seller, buyer = info.get("seller"), info.get("buyer")
        if not info.get("number"):
            errors.append("missing_number")
        if seller and buyer and seller != buyer and owner not in (seller, buyer):
            errors.append("foreign_firm")
        elif not seller or not buyer or seller == buyer:
            errors.append("party")
        elif kind in ("invoice","advance"):
            route = "sale" if owner == seller else "purchase"
    elif kind == "proforma":
        # No invoice identity, NIP or payment is required for a separate, local copy.
        errors = [e for e in errors if e not in ("invalid_buyer","invalid_seller","invalid_date")]
    elif kind == "other" and any(k in info for k in ("seller", "buyer", "number")):
        errors.append("unknown_kind")
    return dict(fields=info, route="review" if errors else route, issues=sorted(set(errors)))


def scan_folder(folder, work, owner, *, ocr=tesseract, progress=None, starts=None, selected=None):
    """Resume one immutable input snapshot. New files or changed splits need a new work directory."""
    owner = nip(owner)
    folder, work = Path(folder).resolve(), Path(work).resolve()
    require(folder.is_dir()
            and not folder.is_relative_to(work), "separate input and output")
    paths = sorted(p for p in folder.iterdir() if not p.is_dir()) if selected is None else sorted(Path(p) for p in selected)
    if selected is not None:
        require(paths and len(set(paths))==len(paths) and all(
            p.is_absolute() and p.parent.resolve()==folder and p.suffix.lower()==".pdf"
            and p.resolve().parent==folder and p.stat().st_size<=32*1024**2 for p in paths),"selection")
    require(all(p.is_file() and not p.is_symlink() for p in paths), "flat input only")
    work.mkdir(parents=True, exist_ok=True)
    state = work / "batch.json"
    require(state.exists() or not any(work.iterdir()), "use empty output directory")
    starts = starts or {}
    require(set(starts) <= {p.name for p in paths}, "unknown input")
    sources = {}
    for p in paths:
        if p.suffix.lower() == ".pdf" and p.stat().st_size <= 32*1024**2:
            sources[p.name] = sha256(p.read_bytes()).hexdigest()
        else:
            sources[p.name] = None
    scope = dict(owner=owner, sources=sources, starts=starts)
    if selected is not None:
        scope["selected"] = True
    batch = json.loads(state.read_bytes()) if state.exists() else dict(scope=scope, files={})
    require(batch["scope"] == scope, "input changed")

    def save():
        _write(state, json.dumps(batch, ensure_ascii=False).encode())

    save()
    for route in ROUTES:
        directory = work / route
        require(directory.resolve().parent == work and not directory.is_symlink(), "invalid output")
        directory.mkdir(exist_ok=True)
    seen = set()
    identities = set()
    for seq, path in enumerate(paths, 1):
        record = batch["files"].setdefault(path.name, {"pages": [], "documents": []})
        if not sources[path.name]:
            record["error"] = "unsupported_or_large"
            save()
            continue
        raw = path.read_bytes()
        require(sha256(raw).hexdigest() == sources[path.name], "input changed")
        try:
            src = pdf.open(stream=raw, filetype="pdf")
        except (RuntimeError, ValueError):
            record["error"] = "unreadable"
            save()
            continue
        with src:
            if src.needs_pass or not src.page_count:
                record["error"] = "locked_or_empty"
                save()
                continue
            pages = record["pages"]
            for i in range(len(pages), src.page_count):
                try:
                    page = read_page(src[i], ocr)
                except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
                    page = dict(issues=[type(exc).__name__], method="failed")
                pages.append(dict(page, page=i+1))
                save()
                if progress:
                    progress(path.name, i+1)
            documents = []
            for group in split(pages, starts.get(path.name)):
                doc = classify([pages[i-1] for i in group], owner)
                key = (sources[path.name], tuple(group))
                if key in seen and not doc["issues"]:
                    doc["route"] = "duplicate"
                elif doc["route"] in ("sale", "purchase"):
                    fields = doc["fields"]
                    if not fields.get("issue"):
                        doc.update(route="review", issues=["missing_date"])
                    else:
                        identity = (fields["seller"], fields["issue"][:4], fields["number"])
                        if identity in identities:
                            doc.update(route="review", issues=["duplicate_candidate"])
                        identities.add(identity)
                seen.add(key)
                target = Path(doc["route"]) / f"{seq:04}-{group[0]:04}.pdf"
                # Keep the original PDF path of already reviewed pre-P8.1 advances.
                if doc["fields"].get("kind")=="advance":
                    previous=next((d for d in record["documents"] if d.get("pages")==group),None)
                    if previous and previous.get("output") in {
                            (Path(route)/target.name).as_posix() for route in ("advance","review")}:
                        legacy=work/previous["output"]
                        require(legacy.resolve().is_relative_to(work) and legacy.is_file() and
                                sha256(legacy.read_bytes()).hexdigest()==previous["digest"],"output changed")
                        documents.append(dict(doc,pages=group,output=previous["output"],digest=previous["digest"]))
                        continue
                prior = next((d for d in record["documents"] if d.get("output") == target.as_posix()), None)
                if prior and (work / target).is_file():
                    require(sha256((work / target).read_bytes()).hexdigest() == prior["digest"],
                            "output changed")
                    documents.append(prior)
                    continue
                try:
                    with pdf.open() as out:
                        out.insert_pdf(src, from_page=group[0]-1, to_page=group[-1]-1)
                        data = out.tobytes(no_new_id=True)
                    _write(work / target, data)
                    doc.update(output=target.as_posix(), digest=sha256(data).hexdigest())
                except (RuntimeError, ValueError):
                    doc.update(route="review", issues=doc["issues"]+["split_failed"])
                documents.append(dict(doc, pages=group))
            record["documents"] = documents
            save()
    return batch
