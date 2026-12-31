from decimal import Decimal, localcontext

from .domain import require
from .validate import amount


def check_balance(postings, gross):
    """Validate positive PLN posting rows against the invoice gross."""
    with localcontext() as ctx:
        ctx.prec = 40
        balance = {"WN": Decimal(0), "MA": Decimal(0)}
        for row in postings:
            side = row.get("side")
            value = amount(row.get("amount"))
            require(side in balance and value > 0 and value == value.quantize(Decimal(".01")),
                    "Некоректний бухгалтерський запис")
            balance[side] += value
        require(balance["WN"] == balance["MA"] == amount(gross) > 0, "Порушено баланс")
        return balance
