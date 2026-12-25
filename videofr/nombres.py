"""Lecture française des nombres usuels. Le texte des sous-titres ne change pas."""

import re

SMALL = [
    "zéro",
    "un",
    "deux",
    "trois",
    "quatre",
    "cinq",
    "six",
    "sept",
    "huit",
    "neuf",
    "dix",
    "onze",
    "douze",
    "treize",
    "quatorze",
    "quinze",
    "seize",
]


def cardinal(n):
    if n < 17:
        return SMALL[n]
    if n < 20:
        return "dix-" + SMALL[n - 10]
    if n < 80:
        base, tail = divmod(n, 10)
        if base == 7:
            base, tail = 6, tail + 10
        text = ["", "", "vingt", "trente", "quarante", "cinquante", "soixante"][base]
        if tail:
            text += (" et " if tail in (1, 11) else "-") + cardinal(tail)
        return text
    if n < 100:
        return "quatre-vingts" if n == 80 else "quatre-vingt-" + cardinal(n - 80)
    for scale, label in [(10**9, "milliard"), (10**6, "million"), (1000, "mille"), (100, "cent")]:
        if n >= scale:
            qty, rest = divmod(n, scale)
            prefix = "" if qty == 1 and scale <= 1000 else cardinal(qty) + " "
            if scale == 1000:
                prefix = prefix.replace("cents ", "cent ").replace("vingts ", "vingt ")
            plural = qty > 1 and (scale >= 10**6 or (scale == 100 and not rest))
            return prefix + label + ("s" if plural else "") + (" " + cardinal(rest) if rest else "")


def pronounce(text, *, group_millions=True):
    if group_millions:
        # Ponctuation de milliers conservée par certaines traductions allemandes.
        # Laisser intacts un séparateur décimal unique, les dates et les adresses IPv4.
        text = re.sub(
            r"(?<!\w)(?<!\d\.)[1-9]\d{0,2}(?:\.\d{3}){2}(?!\w|\.\d)",
            lambda m: m[0].replace(".", " "),
            text,
        )

    def number(m):
        whole = "".join(m[1].split())
        if len(whole) > 12 or (len(whole) > 1 and whole[0] == "0"):
            return " ".join(SMALL[int(c)] for c in whole)
        decimal = m[2] or ""
        return cardinal(int(whole)) + (
            " virgule " + " ".join(SMALL[int(c)] for c in decimal) if decimal else ""
        )

    return re.sub(r"(?<!\w)(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:,(\d+))?(?!\w)", number, text)
