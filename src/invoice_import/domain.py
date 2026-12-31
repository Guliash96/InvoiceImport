import re
from datetime import date


def require(condition, message="Порушено цілісність даних"):
    if not condition:
        raise ValueError(message)


def nip(value):
    require(isinstance(value, str), "Некоректний NIP")
    digits = re.sub(r"[ -]", "", value.strip().upper()).removeprefix("PL")
    require(re.fullmatch("[0-9]{10}", digits) and len(set(digits)) > 1 and
            sum(int(n)*w for n, w in zip(digits, (6,5,7,2,3,4,5,6,7))) % 11
            == int(digits[-1]), "Некоректний NIP")
    return digits


def year_bounds(year, start=None, end=None):
    require(re.fullmatch("[1-9][0-9]{3}", year), "Некоректний рік FK")
    require((start is None) == (end is None), "Вкажіть обидві межі")
    if start is None:
        start, end = year+"-01-01", year+"-12-31"
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    require(a <= b and a.isoformat() == start and b.isoformat() == end,
            "Некоректні межі року FK")
    return dict(start=start, end=end)
