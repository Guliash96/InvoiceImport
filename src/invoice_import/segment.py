"""Ask Gemini for boundaries before OCR. Keep explicit user splits and completed sessions stable."""
import base64
import hashlib
import json

import pymupdf as pdf

from . import storage
from .domain import clean_text, identifier, require

LIMIT = 6 * 1024**2


def parse(candidate, count):
    require(candidate.get("finishReason") == "STOP", "pagination")
    text = "".join(p.get("text", "") for p in candidate["content"]["parts"] if not p.get("thought"))
    rows = json.loads(text)
    require(isinstance(rows, list) and 0 < len(rows) <= count, "pagination")
    cursor = 1
    for row in rows:
        require(isinstance(row, dict) and row.get("status") in ("complete", "incomplete", "other"), "pagination")
        pages = row.get("pages")
        require(isinstance(pages, list) and pages and all(type(n) is int for n in pages)
                and pages == list(range(cursor, cursor+len(pages))), "pagination")
        for key in ("number", "issue", "seller", "buyer"):
            value = row.get(key)
            require(isinstance(value, str) and len(value)<=256 and clean_text(value).isprintable(), "pagination")
        cursor += len(pages)
    require(cursor == count+1, "pagination")
    return rows


def packet(src, start):
    # Only pixels leave the device. Fit both Edge Function limits, even for long scans.
    with pdf.open() as out:
        for i in range(start, min(start+30, len(src))):
            pg = src[i]
            require(pg.rect.get_area()*(165/72)**2 <= 22_000_000, "size")
            image = pg.get_pixmap(dpi=165, colorspace=pdf.csGRAY).tobytes("jpeg", jpg_quality=85)
            page = out.new_page(width=pg.rect.width, height=pg.rect.height)
            page.insert_image(page.rect, stream=image)
            if len(out.tobytes(no_new_id=True)) > LIMIT:
                require(len(out)>1, "size")
                out.delete_page(-1)
                break
        return out.tobytes(no_new_id=True), len(out)


def divide(src, client, firm, progress=None):
    rows = []
    offset = 0
    while offset < len(src):
        data, count = packet(src, offset)
        if progress:
            progress(f"Gemini · PDF {offset+1}–{offset+count} / {len(src)}")
        response = client.edge("segment", firm=firm["id"], document=hashlib.sha256(data).hexdigest(),
                               pdf=base64.b64encode(data).decode("ascii"))
        try:
            part = parse(response["candidate"], count)
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            raise ValueError("pagination") from exc
        if offset+count < len(src):
            # Repeat the last document in the next window, never cut it at a transport limit.
            part.pop()
            require(part, "pagination")
        for row in part:
            row["pages"] = [p+offset for p in row["pages"]]
            rows.append(row)
        offset = rows[-1]["pages"][-1]
    return rows


def plan(home, paths, starts, client, firm, enabled, progress):
    cache = home/"segments.json"
    saved = json.loads(cache.read_bytes()) if cache.exists() else {}
    starts = dict(starts or {})
    hints = {}
    existing = (home/"Podział"/"batch.json").exists()
    for path in paths:
        name = path.name
        if name in starts:
            continue
        if name not in saved and (existing or not enabled):
            continue
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if name not in saved:
            try:
                src = pdf.open(stream=raw, filetype="pdf")
            except (RuntimeError, ValueError):
                continue
            with src:
                if src.needs_pass or len(src)<2:
                    continue
                rows = divide(src, client, firm, progress)
            saved[name] = dict(digest=digest, rows=rows)
            storage.save_json(cache, saved)
        require(saved[name]["digest"] == digest, "changed")
        rows = saved[name]["rows"]
        starts[name] = [row["pages"][0] for row in rows]
        hints.update({(name, row["pages"][0]): row for row in rows})
    return starts, hints


def confirm(row, hint, pages):
    """Treat repeated headings as weak evidence. Explicit conflicting pagination always wins."""
    if not hint:
        return
    require(row["pages"] == hint["pages"], "pagination")
    row["segment"] = hint
    if hint["status"] != "complete":
        row["source"].append("pagination" if hint["status"] == "incomplete" else "unsupported_kind")
        return
    explicit = any(p.get("part") and p["part"] != [n, len(pages)] for n,p in enumerate(pages,1))
    numbers = {identifier(p["number"]).upper() for p in pages if p.get("number")}
    if not explicit and len(numbers)<=1 and (len(pages)>1 or "multiple_documents" not in row["source"]):
        row["source"] = [s for s in row["source"] if s not in ("multiple_documents","pagination")]
    if explicit or len(numbers)>1:
        row["source"].append("pagination")


def compare(hint, fields, check):
    if not hint or not check:
        return
    from .recheck import compact_number
    from .domain import nip
    review = fields.setdefault("ocrReview", [])
    number = compact_number(fields.get("number",""))
    confirmed=check.get("cropConfirmed",())
    if "number" not in confirmed and hint["number"] and compact_number(hint["number"]) != number:
        review.append("number")
    for role in ("seller","buyer"):
        if role in confirmed:
            continue
        try:
            expected = nip(hint[role])
        except ValueError:
            continue
        printed=check.get("printed_ids",[])
        if expected != fields.get(role) and not (fields.get(role) in printed and expected not in printed):
            review.append(role)
    # The boundary pass is secondary to an independently confirmed invoice date.
    if check.get("confirmed"):
        return
    if "issue" not in confirmed and hint["issue"] and hint["issue"] != fields.get("issue"):
        review.append("issue")
    elif (hint["status"]=="complete" and number and compact_number(hint["number"])==number
          and hint["issue"] and not check.get("local") and check.get("ambiguous") is False
          and not check.get("confirmed")):
        # Two matching reads can fill missing OCR, never override a competing printed date.
        check.update(confirmed=True, corroborated=True)
        review[:] = [key for key in review if key!="issue"]
