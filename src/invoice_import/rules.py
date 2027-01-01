"""P5. Build a reviewable domestic posting proposal without reserving or exporting."""
from collections import defaultdict
from decimal import Decimal, localcontext
import re

from .checks import inspect_invoice
from .domain import nip, require
from .duplicates import compare, signature
from .postings import check_balance
from .validate import amount, breakdown, MONEY


def _card(party, card):
    require(card and (card.get("new") is True and card.get("fk") is None
            or type(card.get("fk")) is int and card["fk"] > 0), "incomplete_card")
    if "personRef" in card or "personRef" in party:
        from .fk_cards import check_person
        check_person(party,card)
        return card.get("fk") or "K"
    require(card.get("nip") and party.get("nip"), "incomplete_card")
    require(nip(card["nip"]) == nip(party["nip"]), "card_conflict")
    for key in ("name", "street", "house", "postalCode", "city", "unit"):
        left, right = (" ".join((p.get(key) or "").casefold().split()) for p in (party, card))
        require(key == "unit" or (left and right), "incomplete_card")
        require(left == right, "card_conflict")
    return card.get("fk") or "K"


def _account(plan, code, settlement=False):
    require(isinstance(code, str) and re.fullmatch(r"[0-9]{3}(?:-[0-9]+)*", code),
            "missing_account")
    rows = [a for a in plan["accounts"] if a["code"] == code]
    require(len(rows) == 1, "ambiguous_account" if rows else "missing_account")
    require(rows[0].get("postingAllowed") is True and
            not any(a.get("parent") == code for a in plan["accounts"]), "unconfirmed_account")
    if settlement:
        require(re.fullmatch(r"20[1-4]-3-1", code), "settlement_account")
    else:
        require(code[:3] not in ("201", "202", "203", "204") and
                not rows[0].get("directory"), "analytic_account")
    return code


def _allocate(doc, rules, split):
    if split is not None:
        require(isinstance(split, list) and split, "invalid_split")
        result = []
        for row in split:
            value = amount(row["amount"])
            require(value > 0 and value == value.quantize(Decimal(".01")), "invalid_split")
            result.append((row["account"], value))
        require(sum(v for _, v in result) == amount(doc["net"]), "split_total")
        return result

    basis = rules.get("basis")
    require(basis in ("net", "gross"), "category_basis")
    items = doc.get("items") or []
    categories = [(row.get("category") or "").strip() for row in items]
    require(categories and all(categories), "missing_category")
    winners = list(dict.fromkeys(categories))
    if len(winners) > 1:
        # Multiple labels can map to the same unambiguous account without item prices.
        mapped = [rules["categories"].get(k, []) for k in winners]
        if all(isinstance(v, list) and len(v) == 1 and v == mapped[0] for v in mapped):
            return [(mapped[0][0], amount(doc["net"]))]
        # Values can rank account suggestions, never supply a posting amount.
        totals = defaultdict(Decimal)
        for category, row in zip(categories, items):
            try:
                totals[category] += amount(row.get(basis))
            except ValueError:
                raise ValueError("ambiguous_account") from None
        largest = max(totals.values())
        winners = [k for k, v in totals.items() if v == largest]
        require(len(winners) == 1, "category_tie")
    choices = rules["categories"].get(winners[0], [])
    require(isinstance(choices, list) and choices, "missing_account")
    require(len(choices) == 1, "ambiguous_account")
    return [(choices[0], amount(doc["net"]))]


def _signature(doc):
    key = signature(doc)
    key["number"] = " ".join(key["number"].upper().split())
    return key


def policy_for(config, direction, kind):
    if kind == "advance":
        # Old "advance" was exclusively a sales policy.
        explicit = config.get("advance_" + direction)
        if explicit is not None:
            return explicit
        if direction == "sale" and "advance" in config:
            return config["advance"]
    return config[direction]


def propose(owner, doc, year, plan, rules, card, *, history, split=None, start=None, end=None):
    """history contains parsed documents of this firm, including current peers and FK."""
    result = dict(status="review", direction=None, issues=[], vatGroups=[], postings=[])
    issues = result["issues"]
    try:
        direction, errors = inspect_invoice(owner, doc, year, start=start, end=end)
        result["direction"] = direction
        issues.extend(errors)
        if doc.get("issues"):
            issues.append("source_review")
        if doc.get("route") not in (None, direction) and not (
                doc["kind"]=="advance" and doc.get("route")=="advance"):
            issues.append("route_conflict")
        if not (owner.get("firmId") and plan.get("firmId") == owner["firmId"]
                and nip(plan.get("nip")) == nip(owner["nip"]) and plan.get("year") == year):
            issues.append("wrong_plan")
        if history is None:
            issues.append("missing_history")
        else:
            require(isinstance(history, (list, tuple)), "invalid_history")
            current = _signature(doc)
            for previous in history:
                prior = _signature(previous)
                match = compare(current, prior)
                # Same key as the registry, even when buyer details disagree.
                if (current["number"] and current["number"] == prior["number"]
                        and current["parties"][0] == prior["parties"][0]
                        and current["year"] == prior["year"] and not match):
                    match = "conflicting_sources"
                if doc.get("digest") and doc["digest"] == previous.get("digest"):
                    match = match if match == "duplicate" else "conflicting_sources"
                if match and match not in issues:
                    issues.append(match)
        if issues:
            return result
        party = doc["seller" if direction == "purchase" else "buyer"]
        fk = _card(party, card)
        policy = policy_for(rules, direction, doc["kind"])
        with localcontext() as ctx:
            ctx.prec = 40
            groups = breakdown(doc["vatGroups"], doc["currency"])
            vat_groups = [dict(rate=k, **{f: format(v, ".2f") for f, v in zip(MONEY, values)})
                          for k, values in groups.items()]
            allocations = _allocate(doc, policy, split)
            side, opposite = ("WN", "MA") if direction == "purchase" else ("MA", "WN")
            rows = [dict(side=side, account=_account(plan, code), amount=format(v, ".2f"))
                    for code, v in allocations]
            require(all(r["account"] != policy.get("vat") for r in rows), "vat_account_conflict")
            if amount(doc["vat"]):
                vat = _account(plan, policy.get("vat"))
                rows.append(dict(side=side, account=vat, amount=doc["vat"]))
            base = _account(plan, policy.get("settlement"), True)
            rows.append(dict(side=opposite, account=f"{base}-{fk}", amount=doc["gross"]))
            check_balance(rows, doc["gross"])
            result.update(status="draft", vatGroups=vat_groups, postings=rows)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        issues.append(str(exc) if isinstance(exc, ValueError) and str(exc) else "invalid_input")
    return result
