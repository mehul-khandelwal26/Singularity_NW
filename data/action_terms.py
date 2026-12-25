"""Read economic terms from the description, independently of provider labels."""
import re
from decimal import Decimal
from fractions import Fraction

LABELS = {
    "demerger": r"de[\s-]?merger|spin[\s-]?off",
    "merger": r"merger|amalgamation",
    "reverse_split": r"reverse[\s-]+split|consolidation",
    "split": r"(?:stock |face value )?split|sub[\s-]?division",
    "bonus": r"bonus",
    "rights": r"rights?",
    "buyback": r"buy[\s-]?back",
    "capital_reduction": r"capital reduction|reduction of (?:share )?capital",
    "name_change": r"(?:symbol|name) change|change (?:of|in) (?:company )?(?:symbol|name)|renaming",
    "meeting": r"agm|egm|(?:annual|extra\s*ordinary) general meeting",
    "dividend": r"(?:(?:interim|final|special)\s+)?div(?:idend)?",
    "other": r"book closure|interest payment|postal ballot",
}
TOKEN = re.compile(r"\b(?:" + "|".join(f"(?P<{k}>{v})" for k, v in LABELS.items()) + r")\b")
NUMBER = r"\d+(?:\.\d+)?"
MONEY = r"(?:rs\.?|re\.?|inr|\u20b9)\s*"
RATIO = re.compile(r"(?<![\d.-])(\d+)\s*(?::|/|for|to)\s*(\d+)(?![\d.]|\s*%|\s*:\s*\d)")


def amount(text):
    values = re.findall(MONEY + "(" + NUMBER + r")(?![\d.]|\s*%)", text)
    if not values:
        values = re.findall(r"(?<![\d.-])(" + NUMBER + r")\s*(?:inr|rupees|per share)\b", text)
    if len(values) == 1 and Decimal(values[0]) > 0:
        return Decimal(values[0])
    return None


def terms(kind, text):
    result = dict(category=kind, subtype="", old_face=None, new_face=None,
                  ratio="", factor=None, cash=None, subscription=None, premium=None,
                  issue="")
    ratios = RATIO.findall(text)
    if re.search(r"\d+:\d+:\d+", text):
        ratios = []
    if kind in ("split", "reverse_split"):
        faces = re.findall(MONEY + "(" + NUMBER + ")", text)
        if not faces:
            faces = re.findall(r"(?:from|to)\s*(" + NUMBER + ")", text)
        if len(faces) == 2 and re.search(r"\bto\b|->", text) and "%" not in text:
            old, new = map(Decimal, faces)
            result.update(old_face=old, new_face=new)
            if old > 0 and new > 0 and old != new:
                factor = Fraction(old) / Fraction(new)
                result.update(factor=factor, ratio=f"{factor.numerator}:{factor.denominator}")
                if factor < 1:
                    result["category"] = "reverse_split"
                elif kind == "reverse_split":
                    result["issue"] = "consolidation increases shares"
        if not result["factor"]:
            result["issue"] = "missing or invalid face values"
    elif kind in ("bonus", "rights"):
        if len(ratios) == 1 and all(int(n) > 0 for n in ratios[0]):
            n, d = map(int, ratios[0])
            result["ratio"] = f"{n}:{d}"
            if kind == "bonus":
                result["factor"] = 1 + Fraction(n, d)
        else:
            result["issue"] = "invalid entitlement"
        if kind == "rights":
            if "premium" in text and "including" not in text:
                result["premium"] = amount(text)
            else:
                result["subscription"] = amount(text.split("including")[0])
    elif kind == "dividend":
        result["subtype"] = next((s for s in ("final", "special", "interim")
                                   if text.startswith(s)), "cash")
        result["cash"] = amount(text)
        if not result["cash"]:
            result["issue"] = "cash amount unclear"
    elif kind == "meeting":
        result["subtype"] = "EGM" if text.startswith(("egm", "extra")) else "AGM"
    elif kind == "unresolved":
        result["issue"] = "unrecognized description"
    return result


def parse(subject):
    text = " ".join((subject or "").casefold().split())
    text = re.sub(r"meeting(?=div)", "meeting ", text)
    text = re.sub(r"\bf\.?\s*v\.?\s+", "face value ", text)
    text = re.sub(r"(?<=\d)\s*:\s*(?=\d)", ":", text)
    text = re.sub(r"split\s*\(sub[- ]?division\)", "split", text)
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    matches = list(TOKEN.finditer(text))
    if not matches:
        return [terms("unresolved", text)]
    result = []
    for index, match in enumerate(matches):
        end = len(text)
        if index + 1 < len(matches):
            end = matches[index + 1].start()
        result.append(terms(match.lastgroup, text[match.start():end]))
    return result
