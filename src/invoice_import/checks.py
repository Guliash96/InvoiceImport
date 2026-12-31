from datetime import date

from . import duplicates, trade
from .domain import nip, year_bounds
from .validate import reconcile


def classify(owner, doc):
    if doc.get("conflicts") or any(e.get("conflicts") for field in
            doc.get("evidenceByField", {}).values()
            for e in (field if isinstance(field, list) else [field])):
        return None, "review", ["conflicting_sources"]
    if doc["kind"] in ("proforma", "policy", "statement", "attachment", "qr"):
        return None, "attachment", ["attachment"]
    if doc["kind"] not in ("invoice", "advance", "correction"):
        return None, "review", ["ambiguous_role"]
    own = []
    known = []
    invalid = False
    for role in ("seller", "buyer"):
        party = doc.get(role) or {}
        if party.get("role") != role or party.get("ambiguous") or party.get("conflicts"):
            return None, "review", ["ambiguous_role"]
        key = duplicates.identity(party)
        match = key == ("PL", owner["nip"])
        if party.get("nip") and (party.get("country") or "PL").upper() == "PL" and not key:
            invalid = True
        name = " ".join((party.get("name") or "").casefold().split())
        if name and owner.get("name") and (name == " ".join(owner.get("name", "").casefold().split())) != match:
            return None, "review", ["conflicting_sources"]
        if match:
            own.append(role)
        known.append(bool(key or (role == "buyer" and party.get("personName")
                                  and not party.get("nip") and not party.get("vatId"))))
    if len(own) != 1:
        if invalid:
            return None, "review", ["invalid_nip"]
        if not own and all(known):
            return None, "foreign_firm", ["foreign_firm"]
        return None, "review", ["ambiguous_role"]
    direction = "sale" if own[0] == "seller" else "purchase"
    reasons = ["own_" + own[0]]
    if invalid or not all(known):
        return direction, "review", reasons + ["invalid_nip" if invalid else "unknown_party"]
    return direction, direction, reasons


def inspect_invoice(owner, doc, year, *, start=None, end=None):
    """Check one parsed invoice against the selected firm's accounting year."""
    bounds = year_bounds(year, start, end)
    direction, _, reasons = classify(dict(owner, nip=nip(owner["nip"])), doc)
    issues = [r for r in reasons if r not in ("own_seller", "own_buyer")]
    if doc["kind"] not in ("invoice", "advance"):
        return direction, issues + ["unsupported_kind"]
    if not isinstance(doc.get("number"), str) or not doc["number"].strip():
        issues.append("missing_number")
    if doc.get("currency") != "PLN":
        issues.append("currency")
    flags = trade.signals(doc, direction)
    if flags:
        issues.extend(flags)
        if "tax_review" not in flags:
            issues.append("tax_review")
    issued = (doc.get("dates") or {}).get("issue")
    try:
        if date.fromisoformat(issued).isoformat() != issued:
            raise ValueError
        if not bounds["start"] <= issued <= bounds["end"]:
            issues.append("outside_year")
    except (ValueError, TypeError):
        issues.append("invalid_issue")
    try:
        reconcile(doc)
    except ValueError:
        issues.append("amounts")
    return direction, issues
