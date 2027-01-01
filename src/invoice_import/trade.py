"""Review signals only. Never assign a tax regime or convert amounts."""
import re

from .domain import nip

EU = set("AT BE BG HR CY CZ DE DK EE ES FI FR GR HU IE IT LT LU LV MT NL PL PT RO SE SI SK".split())
OTHER = set("""AD AE AF AG AI AL AM AO AQ AR AS AU AW AX AZ BA BB BD BF BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ
CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX DJ DM DO DZ EC EG EH ER ET FJ FK FM FO GA GB GD GE GF GG GH GI GL
GM GN GP GQ GS GT GU GW GY HK HM HN HT ID IL IM IN IO IQ IR IS JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC
LI LK LR LS LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MU MV MW MX MY MZ NA NC NE NF NG NI NO NP NR NU NZ OM
PA PE PF PG PH PK PM PN PR PS PW PY QA RE RS RU RW SA SB SC SD SG SH SJ SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG
TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW""".split())


def signals(doc, direction):
    issues = []
    extended = doc.get("tradeRead")
    countries = {}
    for role in ("seller", "buyer"):
        party = doc.get(role) or {}
        country = (party.get("country") or ("" if extended else "PL")).upper()
        countries[role] = country
        vat = re.sub(r"[ .-]", "", party.get("vatId") or "").upper()
        if country not in EU and country not in OTHER:
            issues.append("country_unknown")
        elif country != "PL":
            issues.append("foreign_party")
            if not vat:
                issues.append("missing_vat_id")
        if country != "PL" and party.get("nip"):
            issues.append("country_conflict")
        if vat and vat[:2].isalpha() and {"EL":"GR"}.get(vat[:2], vat[:2]) != country:
            issues.append("country_conflict")
        if country == "PL" and vat and not extended:
            issues.append("tax_review")
        if country == "PL" and vat:
            try:
                if nip(vat) != nip(party.get("nip")):
                    issues.append("country_conflict")
            except ValueError:
                issues.append("country_conflict")
    if doc.get("currency") != "PLN":
        issues.append("foreign_currency" if doc.get("currency") else "missing_currency")
    for field in ("reverseCharge", "foreignVat"):
        flag = doc.get(field)
        if flag in (True, "yes"):
            issues.append(field + "_review")
        elif flag not in (False, "no") and (extended or flag):
            issues.append("tax_unknown")
    rows = doc.get("items") or []
    if extended and not doc.get("vatGroups"):
        issues.append("missing_groups")
    kinds = {r.get("supply") for r in rows if isinstance(r, dict)} if isinstance(rows, list) else set()
    if doc.get("exception"):
        issues.append("special_service")
    if extended or "foreign_party" in issues or any(kinds):
        if not kinds or kinds - {"goods", "service", "mixed"}:
            issues.append("unknown_supply")
        # Separately identified domestic lines still pass account allocation checks.
        domestic=all(country=="PL" for country in countries.values()) and doc.get("currency")=="PLN"
        if "mixed" in kinds or (not domestic and {"goods", "service"} <= kinds):
            issues.append("mixed_supply")
        seller = countries["seller"]
        if direction == "purchase" and seller != "PL" and seller in EU | OTHER:
            if kinds == {"goods"}:
                issues.append("foreign_goods")
            if kinds == {"service"} and not any(k in issues for k in
                    ("country_conflict", "country_unknown", "special_service", "foreignVat_review")):
                issues.append("service_import_eu" if seller in EU else "service_import_other")
    return list(dict.fromkeys(issues))
