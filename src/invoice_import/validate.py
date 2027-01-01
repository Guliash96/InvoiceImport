"""Conservative field checks for the in-memory dry run."""
import re
from decimal import Decimal, ROUND_HALF_UP, localcontext

from .domain import require

MONEY = ("net", "vat", "gross")


def amount(value):
    if not isinstance(value, str) or not re.fullmatch(r"-?\d{1,18}(?:\.\d{1,8})?", value, re.ASCII):
        raise ValueError
    return Decimal(value)


def totals(row):
    values = tuple(amount(row.get(k)) for k in MONEY)
    if any(v < 0 or v != v.quantize(Decimal(".01")) for v in values):
        raise ValueError
    if values[0] + values[1] != values[2]:
        raise ValueError
    return values


def vat_matches(values,rate):
    net,vat,gross=values
    pct=Decimal(rate)
    direct=(net*pct/100).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
    inverse=(gross*pct/(100+pct)).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
    return vat in (direct,inverse)


def vat_rate(value):
    """Canonical rate for the domestic invoice summary. Keep 0, ZW and NP distinct."""
    require(isinstance(value, str), "rate")
    rate = " ".join(value.upper().split())
    combined = re.fullmatch(r"(23|8)\s*%?\s*LUB\s*(22|7)\s*%?", rate)
    if combined and combined.groups() in (("23", "22"), ("8", "7")):
        return combined[1]
    if rate in ("ZWOLNIONE OD PODATKU", "ZWOLNIONE", "ZW."):
        return "ZW"
    if rate in ("N.P.", "NP.", "NIE PODLEGA", "NIE PODLEGA OPODATKOWANIU"):
        return "NP"
    return rate.removesuffix("%").strip()


def breakdown(rows, currency):
    """Read the printed VAT summary, once per normalized rate."""
    require(isinstance(rows, list) and rows, "missing_groups")
    groups = {}
    for row in rows:
        require(isinstance(row, dict) and row.get("currency", currency) == currency, "currency")
        rate = vat_rate(row.get("rate"))
        require(rate in ("23", "8", "5", "0", "ZW", "NP"), "unsupported_vat")
        require(rate not in groups, "duplicate_rate")
        values = totals(row)
        if rate in ("0", "ZW", "NP"):
            require(not values[1], "Розбіжність VAT")
        else:
            require(vat_matches(values, rate), "Розбіжність VAT")
        groups[rate] = values
    return groups


def reconcile(doc):
    """Compare invoice totals with VAT groups, independently of items and balances."""
    with localcontext() as ctx:
        ctx.prec = 40
        total = totals(doc)
        require(total[0] > 0, "Потрібна додатна сума netto")
        groups = breakdown(doc.get("vatGroups"), doc.get("currency"))
        require(tuple(map(sum, zip(*groups.values()))) == total, "Розбіжність підсумків")


def drop_breakdown(fields):
    """Receipts list a campaign and then its parts: keep campaigns when that gives exactly the total."""
    rows=fields.get("items") or []
    try:
        values=[amount(r.get("gross")) for r in rows]
        total=amount(fields.get("gross"))
    except (ValueError,AttributeError):
        return
    if total<=0 or sum(values)!=2*total:
        return
    kept=[]
    i=0
    while i<len(rows):
        rest=Decimal(0)
        j=i+1
        while j<len(rows) and rest<values[i]:
            rest+=values[j]
            j+=1
        if rest!=values[i]:
            return
        kept.append(rows[i])
        i=j
    fields.setdefault("autoFix",[]).append(dict(field="items",before=str(len(rows)),after=str(len(kept))))
    fields["items"]=kept


def line_mismatch(row):
    """(quantity, price, net) when a printed line does not multiply out, else None."""
    try:
        q,p,net,gross=(amount(row.get(k)) for k in ("quantity","unitPrice","net","gross"))
    except ValueError:
        return None
    slack=max(Decimal(".01"),Decimal(".005")*abs(q))
    # The printed unit price may be net or gross.
    if abs(q*p-net)<=slack or abs(q*p-gross)<=slack:
        return None
    return q,p,net


def fix_quantities(fields):
    """Repair a misread quantity only when net / unit price proves it exactly."""
    unsolved=False
    for n,row in enumerate(fields.get("items") or [],1):
        bad=line_mismatch(row)
        if not bad:
            continue
        q,p,net=bad
        exact=net/p if p else Decimal(0)
        if exact>0 and exact==exact.quantize(Decimal(".001")) and exact*p==net:
            new=format(exact.normalize(),"f")
            fields.setdefault("autoFix",[]).append(dict(line=n,field="quantity",before=row["quantity"],after=new))
            row["quantity"]=new
        else:
            unsolved=True
    return unsolved


def line_amounts(quantity,price,rate):
    """Net, VAT and gross of an edited line, as strings."""
    try:
        q,p=amount(quantity.replace(",",".")),amount(price.replace(",","."))
    except ValueError:
        return None
    cent=Decimal(".01")
    net=(q*p).quantize(cent,rounding=ROUND_HALF_UP)
    rate=rate.strip().removesuffix("%").strip()
    vat=(net*Decimal(rate if rate.isdigit() else 0)/100).quantize(cent,rounding=ROUND_HALF_UP)
    return format(net,"f"),format(vat,"f"),format(net+vat,"f")
