"""Compare logical invoices. A connected component must agree pairwise."""
from datetime import date
from itertools import combinations

from .domain import nip, require
from .validate import amount as parse_amount


def identity(party):
    country = (party.get("country") or "PL").upper()
    if country == "PL" and party.get("nip"):
        try:
            return ("PL", nip(party["nip"]))
        except (ValueError, AttributeError):
            return None
    if party.get("country") and country != "PL" and party.get("vatId"):
        return (country, party["vatId"])
    return None


def signature(doc):
    issued = (doc.get("dates") or {}).get("issue")
    try:
        year = date.fromisoformat(issued).year if issued else None
    except (ValueError, TypeError):
        year = None
    amounts = []
    for field in ("net", "vat", "gross"):
        value = doc.get(field)
        try:
            amounts.append(parse_amount(value))
        except ValueError:
            amounts.append(None)
    parties = tuple(identity(doc.get(role) or {}) for role in ("seller", "buyer"))
    names = tuple(" ".join((p.get("personName") or p.get("name") or "").casefold().split())
                  for p in (doc.get("seller") or {}, doc.get("buyer") or {}))
    ksef = (doc.get("ksefId") or "").strip() if doc.get("ksefVerified", True) is True else ""
    details = {role + "." + k: v for role in ("seller", "buyer")
               for k, v in (doc.get(role) or {}).items()
               if k in ("name", "personName", "street", "city", "house", "postalCode", "unit", "country")}
    return dict(details=details, parties=parties, names=names, number=(doc.get("number") or "").strip(),
                year=year, ksef=ksef, kind=doc["kind"],
                original=doc.get("originalRef"), dates=doc.get("dates"),
                currency=doc.get("currency"), amounts=amounts,
                items=doc.get("items") or [], vatGroups=doc.get("vatGroups") or [])


def compare(a, b):
    same_id = a["ksef"] and a["ksef"] == b["ksef"]
    same_number = a["number"] and a["number"] == b["number"]
    pairs = list(zip(a["parties"], b["parties"]))
    if not same_id:
        if any(x and y and x != y for x, y in pairs):
            return None
        if a["year"] and b["year"] and a["year"] != b["year"]:
            return None
        if a["kind"] != b["kind"] and not same_number:
            return None
        if not same_number:
            name_match = any(x and x == y and not (i and j)
                             for x, y, (i, j) in zip(a["names"], b["names"], pairs))
            gross = a["amounts"][-1]
            if a["number"] and b["number"] and all(x and y for x, y in pairs):
                return None
            if not name_match and (gross is None or gross != b["amounts"][-1]):
                return None
            return "duplicate_candidate"
    fields = ("ksef", "number", "kind", "original", "currency", "items", "vatGroups")
    if (any(k in b["details"] and b["details"][k] != v for k, v in a["details"].items())
            or any(a[k] and b[k] and a[k] != b[k] for k in fields)
            or any(x and y and x != y for x, y in pairs)
            or any(x is not None and y is not None and x != y
                   for x, y in zip(a["amounts"], b["amounts"]))
            or any(v and (b["dates"] or {}).get(k) not in (None, v)
                   for k, v in (a["dates"] or {}).items())):
        return "conflicting_sources"
    if (same_number and all(a["parties"]) and a["year"] and a["currency"]
            and None not in a["amounts"] and (a["kind"] != "correction" or a["original"])
            and all(a[k] == b[k] for k in a if k not in ("names", "ksef"))):
        return "duplicate"
    return "duplicate_candidate"


def groups(documents, current):
    """History rows follow current rows. History alone never produces output."""
    require(0 <= current <= len(documents), "Некоректний розмір партії")
    keys = [signature(d) for d in documents]
    edges = [{} for _ in keys]
    for i, j in combinations(range(len(keys)), 2):
        result = compare(keys[i], keys[j])
        if result:
            edges[i][j] = edges[j][i] = result
    visited = set()
    for i in range(current):
        if i in visited:
            continue
        members, todo = set(), [i]
        while todo:
            node = todo.pop()
            if node not in members:
                members.add(node)
                todo.extend(edges[node].keys() - members)
        visited.update(members)
        flags = {edges[x].get(y) for x, y in combinations(members, 2)}
        if "conflicting_sources" in flags:
            status = "conflicting_sources"
        elif flags - {"duplicate"}:
            status = "duplicate_candidate"
        else:
            status = "duplicate" if flags else None
        yield sorted(x for x in members if x < current), max(members) >= current, status
