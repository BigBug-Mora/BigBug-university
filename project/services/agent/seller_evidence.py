"""Extract typed evidence locally. Only these values can reach the seller model."""

import re
import unicodedata
from decimal import Decimal

from project.shared.seller_proposals import COUNTS, Change


NUMBERS = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
    "eighteen", "nineteen", "twenty",
)
TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
WORD_VALUES = {word: index for index, word in enumerate(NUMBERS)} | {
    word: index * 10 for index, word in enumerate(TENS, 2)
}
ONES = "|".join(NUMBERS[1:10])
BELOW_HUNDRED = rf"(?:(?:{'|'.join(TENS)})(?:[ -](?:{ONES}))?|{'|'.join(NUMBERS[:20])})"
WORDS = rf"(?:(?:{ONES}) hundred(?: (?:and )?{BELOW_HUNDRED})?|{BELOW_HUNDRED})"
NUMBER = rf"(?<![\w./])(?<!\d,)(?:-?(?:\d{{1,3}}(?:,\d{{3}}){{1,4}}|\d{{1,14}})(?:\.\d{{1,6}})?|{WORDS})(?!\w|\.\d|,\d)"
COUNT_TERMS = {
    "bedroom_count": r"bedrooms?",
    "bathroom_count": r"bathrooms?",
    "covered_parking_spaces": r"covered parking (?:spaces?|spots?)",
    "parking_spaces": r"(?<!covered )parking (?:spaces?|spots?)",
}
BOOLEAN_TERMS = {
    "vehicle_access": r"vehicle access",
    "has_electricity": r"electricity",
    "has_mains_water": r"mains water",
    "has_well_water": r"well water",
    "has_garden": r"(?:a )?garden",
    "has_boundary_wall": r"(?:a )?boundary wall",
    "price_negotiable": r"(?:the )?price (?:is )?negotiable",
}
AREA_UNITS = {
    "sq_ft": r"sq\.?\s*ft\.?|square feet|square foot|ft²",
    "sq_m": r"sq\.?\s*m\.?|square metres?|square meters?|m²",
    "perch": r"perch(?:es)?",
    "acre": r"acres?",
    "hectare": r"hectares?",
}
WIDTH_UNITS = {"ft": r"feet|foot|ft\.?", "m": r"metres?|meters?|m\.?"}
APPROXIMATE = re.compile(r"\b(?:roughly|about|around|approx(?:imately)?|maybe|i think|estimate[ d]*)\b")
CORRECTION = re.compile(r"\b(?:correction|actually|instead|change|correct(?:ion)?\s+to)\b")
UNANSWERED = re.compile(r"\b(?:don['’]t know|do not know|unknown|no idea|not sure whether|not sure if)\b")
ACCESS_ROAD = re.compile(r"\b(?:access road|approach road)\b")
MAIN_ROAD = re.compile(r"\b(?:main road|highway)\b")
CLAUSE_BREAK = re.compile(r"[,;!?](?!\d)|\band\b")
ALTERNATIVE = re.compile(rf"{NUMBER}\s*(?:\b(?:to|or)\b|–)\s*{NUMBER}|\d\s*-\s*\d")
AREA_TARGET = re.compile(r"\b(?:land|plot|lot|floor|interior|unit)\b")
NEGATED = re.compile(r"\b(?:not|never|no|don['’]t have|doesn['’]t have)\s*$")


def number(raw):
    if not raw[0].isalpha():
        return Decimal(raw.replace(",", ""))
    words = raw.replace("-", " ").split()
    if "hundred" in words:
        return Decimal(100 * WORD_VALUES[words[0]] + sum(WORD_VALUES.get(word, 0) for word in words[2:]))
    return Decimal(sum(WORD_VALUES[word] for word in words))


def measurements(text, units):
    for key, unit in units.items():
        for match in re.finditer(rf"({NUMBER})\s*({unit})(?!\w)", text):
            yield match, key


def changes_in(text, property_type, follow_up):
    # NFC preserves squared unit symbols. Text and unknown words never reach the provider.
    text = " ".join(unicodedata.normalize("NFC", text).casefold().split())
    if UNANSWERED.search(text) or text.endswith("?"):
        return [], None, False
    if ALTERNATIVE.search(text):
        return [], "choose_value", False
    approximate = bool(APPROXIMATE.search(text))
    changes = []
    for field, term in COUNT_TERMS.items():
        for match in re.finditer(rf"({NUMBER})\s+(?:total\s+)?(?:{term})(?!\w)", text):
            if NEGATED.search(text[:match.start()]):
                continue
            value = number(match[1])
            if value == value.to_integral_value() and 0 <= value <= 32767:
                changes.append(Change(field=field, value=int(value), approximate=approximate))
    for floor in re.finditer(rf"\b(?:apartment\s+)?floor\s+(?:number\s+)?({NUMBER})", text):
        if any(re.match(rf"\s*{unit}", text[floor.end():]) for unit in AREA_UNITS.values()):
            continue
        value = number(floor[1])
        if value == value.to_integral_value() and -32768 <= value <= 32767:
            changes.append(Change(field="apartment_floor_no", value=int(value), approximate=approximate))
    changes.extend(boolean_changes(text, approximate))

    for match, unit in measurements(text, AREA_UNITS):
        labels = AREA_TARGET.findall(CLAUSE_BREAK.split(text[:match.start()])[-1])
        if (unit not in ("sq_ft", "sq_m") or property_type == "land"
                or (labels and labels[-1] in ("land", "plot", "lot"))):
            field = "land_area"
        else:
            field = "floor_area"
        value = number(match[1])
        if value > 0:
            changes.append(Change(field=field, value=format(value, "f"), unit=unit, approximate=approximate))

    for match, unit in measurements(text, WIDTH_UNITS):
        before = CLAUSE_BREAK.split(text[:match.start()])[-1]
        after = CLAUSE_BREAK.split(text[match.end():], maxsplit=1)[0]
        description = f"{before} {after}"
        if MAIN_ROAD.search(description) or (
            not ACCESS_ROAD.search(description)
            and not (follow_up == "access_road_width" and re.fullmatch(
                r"[\s.]*?(?:(?:it(?:'s| is)|is|roughly|around|about|approximately)\s+)*(?:wide\s*)?[.\s]*",
                description,
            ))
        ):
            return changes, "which_road", False
        value = number(match[1])
        if 0 < value < 10_000_000 and value.normalize().as_tuple().exponent >= -3:
            changes.append(Change(field="access_road_width", value=format(value.normalize(), "f"), unit=unit,
                                  approximate=approximate))
    changes.extend(price_changes(text, approximate))
    if follow_up in COUNTS and not changes:
        if re.fullmatch(NUMBER, text.rstrip(".")):
            value = number(text.rstrip("."))
            minimum = -32768 if follow_up == "apartment_floor_no" else 0
            if value == value.to_integral_value() and minimum <= value <= 32767:
                changes.append(Change(field=follow_up, value=int(value), approximate=approximate))
    return changes, None, bool(CORRECTION.search(text))


def boolean_changes(text, approximate):
    for field, term in BOOLEAN_TERMS.items():
        if field == "price_negotiable":
            if re.search(r"\b(?:price is (?:not )?negotiable|non.negotiable|negotiable price)\b", text):
                value = not bool(re.search(r"\b(?:not negotiable|non.negotiable)\b", text))
                yield Change(field=field, value=value, approximate=approximate)
            continue
        for match in re.finditer(
            rf"\b(?:(?P<before>do not have|don['’]t have|does not have|doesn['’]t have|"
            rf"no|without|has|have|there is)\s+(?:{term})\b"
            rf"|(?:{term})\b\s*(?::|is|=)\s*(?P<after>not available|unavailable|available|no|yes|false|true)\b)",
            text,
        ):
            value = (match["before"] or match["after"]) in ("has", "have", "there is", "available", "yes", "true")
            yield Change(field=field, value=value, approximate=approximate)


def price_changes(text, approximate):
    currencies = r"(?:lkr|rs\.?|rupees?)"
    scales = {"thousand": 1_000, "million": 1_000_000, "lakh": 100_000, "crore": 10_000_000}
    amount = r"(?:\d{1,3}(?:,\d{3}){1,4}|\d{1,15})(?:\.\d{1,2})?(?:\s+(?:thousand|million|lakh|crore))?"
    for match in re.finditer(
        rf"\b(?:{currencies}\s*(?P<before>{amount})|(?P<after>{amount})\s*{currencies})(?!\w|\.\d|,\d)"
        rf"(?:\s*(?P<per>\bper\b[^,.;!?]*))?", text,
    ):
        per_area_unit = None
        if match["per"]:
            per_area_unit = next((key for key, unit in AREA_UNITS.items()
                                  if re.match(rf"per\s+{unit}(?!\w)", match["per"])), None)
            if per_area_unit is None:
                continue
        words = (match["before"] or match["after"]).split()
        value = number(words[0]) * (scales[words[1]] if len(words) > 1 else 1)
        if 0 < value < 10**16:
            yield Change(field="entered_price", value=format(value.normalize(), "f"), unit="LKR", approximate=approximate,
                         per_area_unit=per_area_unit)
