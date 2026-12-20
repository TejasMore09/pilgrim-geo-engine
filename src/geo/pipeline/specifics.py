"""What a question is specifically about, worked out by code, so two different things never share a group.

An LLM asked "is this the same question?" tends to say yes to "Does Dove shampoo cause hair fall?" and
"Does Sebamed shampoo cause hair fall?". These rules decide the clear cases before it is asked.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

_PRODUCT_TYPES = {
    "shampoo": r"shampoos?",
    "conditioner": r"conditioners?",
    "serum": r"serums?",
    "oil": r"(hair )?oils?|oiling",
    "mask": r"masks?",
    "tablet": r"tablets?|pills?|capsules?|gumm(y|ies)|supplements?",
    "tonic": r"tonics?|sprays?|mists?|lotions?",
}

_SITUATIONS = {
    "dandruff": r"dandruff|flak\w*",
    "itching": r"itch\w*",
    "infection": r"fungal|infection|psoriasis|dermatitis|pimples?|lice",
    "pregnancy": r"pregnan\w*|postpartum|delivery|childbirth|breastfeeding",
    "water": r"hard water|borewell|salt water",
    "hormones": r"thyroid|pcos|pcod|hormon\w*|menopause",
    "illness": r"chemo\w*|dengue|fever|covid|typhoid|illness|surgery|cancer",
    "bald": r"bald\w*|hairline|patch(es)?|crown",
    "dry": r"dry|frizz\w*|damaged?|rough|breakage",
    "oily": r"oily|greasy",
    "curly": r"curly|wavy",
    "season": r"monsoon|winter|summer|season\w*",
    "stress": r"stress|sleep|anxiety",
    "food": r"diet|foods?|eat\w*|vitamins?|iron|protein|deficien\w*",
    "helmet": r"helmets?|caps?",
    "eyebrows": r"eyebrows?|beard",
    "pets": r"pets?|cats?|dogs?|puppy",
}

# First words too common to identify a brand or an ingredient on their own.
_COMMON = {
    "advanced", "anti", "ayurvedic", "black", "damage", "essential", "green", "growth", "hair", "herbal",
    "homemade", "natural", "organic", "plant", "protein", "scalp", "serum", "shampoo", "stem", "vitamin",
    "water", "white",
}  # fmt: skip


@dataclass(frozen=True)
class Specifics:
    names: frozenset[str]
    types: frozenset[str]
    situations: frozenset[str]


class SpecificsFinder:
    """Knows the brands and ingredients seen in the comments so far."""

    def __init__(self, names: Iterable[str]) -> None:
        terms = {term for name in names if (term := _short_name(name))}
        self._names = (
            re.compile(rf"\b({'|'.join(re.escape(t) for t in sorted(terms, key=len, reverse=True))})\b")
            if terms
            else None
        )

    def find(self, question: str) -> Specifics:
        text = question.lower()
        return Specifics(
            names=frozenset(m.group(0) for m in self._names.finditer(text)) if self._names else frozenset(),
            types=_matches(_PRODUCT_TYPES, text),
            situations=_matches(_SITUATIONS, text),
        )


def could_match(a: Specifics, b: Specifics) -> bool:
    if a.names != b.names:
        return False
    if not a.names and a.types != b.types:
        return False
    return bool(a.situations & b.situations) or not (a.situations or b.situations)


def _matches(patterns: dict[str, str], text: str) -> frozenset[str]:
    return frozenset(key for key, pattern in patterns.items() if re.search(rf"\b({pattern})\b", text))


def _short_name(name: str) -> str:
    """ "rosemary oil" -> "rosemary", "the derma co" -> "derma co", "vitamin d" -> "vitamin d"."""
    words = name.lower().removeprefix("the ").split()
    if not words:
        return ""
    if len(words) > 1 and (len(words[0]) < 5 or words[0] in _COMMON):
        return " ".join(words[:2])
    return "" if len(words[0]) < 3 or words[0] in _COMMON else words[0]
