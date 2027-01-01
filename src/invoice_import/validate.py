"""Conservative field checks for the in-memory dry run."""
import re
from collections import defaultdict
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


def breakdown(rows, currency, groups, *, printed=(), checked_items=None):
    by_rate = defaultdict(lambda: [Decimal(0)] * 3)
    if not isinstance(rows, list):
        raise ValueError
    for index,row in enumerate(rows):
        if not isinstance(row, dict) or row.get("currency", currency) != currency:
            raise ValueError
        rate = row.get("rate")
        if rate not in ("23", "8", "5", "0", "ZW", "NP") or groups and rate in by_rate:
            raise ValueError
        values = totals(row)
        if rate in ("0", "ZW", "NP") and values[1]:
            raise ValueError
        if rate.isdigit() and not vat_matches(values,rate):
            # A printed VAT subtotal can be the exact sum of individually rounded lines.
            if groups:
                require(checked_items and tuple(checked_items.get(rate,()))==values, "Розбіжність VAT")
            else:
                proof=[index,rate,*(format(v,".2f") for v in values)]
                expected=(values[0]*Decimal(rate)/100).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
                require(proof in printed and abs(expected-values[1])==Decimal(".01"), "Розбіжність VAT")
        for i, value in enumerate(values):
            by_rate[rate][i] += value
    return by_rate


def reconcile(doc):
    """Check supplied totals without changing the source or inferring missing rows."""
    with localcontext() as ctx:
        ctx.prec = 40
        total = totals(doc)
        require(total[0] > 0, "Потрібна додатна сума netto")
        items = breakdown(doc.get("items"), doc.get("currency"), False, printed=doc.get("ocrPrintedVat",()))
        groups = breakdown(doc.get("vatGroups"), doc.get("currency"), True, checked_items=items)
        require(items and items == groups, "Розбіжність позицій і груп VAT")
        require(tuple(map(sum, zip(*items.values()))) == total, "Розбіжність підсумків")
        if doc.get("payable") is not None:
            require(amount(doc["payable"]) == total[2], "Перевірте суму до сплати")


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
