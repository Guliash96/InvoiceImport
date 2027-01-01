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
