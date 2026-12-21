"""Rules a draft must pass before anyone sees it as ready. Plain code, so the result is repeatable.

Cosmetics may talk about cleaning, conditioning, breakage and how hair feels. They may not promise to
cure, treat, regrow or stop hair loss. The rules are stricter than a person would be: a blocked draft
costs a rewrite, a missed claim could end up on the website.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from geo.brands import BrandDetector


@dataclass(frozen=True)
class Problem:
    rule: str
    text: str
    advice: str

    def __str__(self) -> str:
        return f"{self.rule}: '{self.text}'. {self.advice}"


# Never allowed, not even in a denial or a heading.
_NEVER: list[tuple[str, str, str]] = [
    ("medical claim", r"\b(cur(e|es|ed|ing)|heal(s|ed|ing)?|therap(y|ies|eutic))\b", "Cosmetics can't claim this. Remove it."),
    ("regrowth claim", r"\bre-?grow(s|th|ing|n)?\b|\bnew hair\b|\bgrow(s|ing)? (hair )?back\b", "Remove the regrowth idea completely."),
    ("treats a condition", r"(?<!colour-)(?<!color-)(?<!chemically )(?<!heat-)\btreat(s|ed|ing)?\b", "Say 'cares for' or 'is made for'."),
    ("names a condition", r"\b(alopecia|baldness|telogen effluvium|dermatitis|psoriasis|fungal infection)\b", "Remove the condition."),
    ("names a medicine", r"\b(minoxidil|finasteride|dutasteride|ketoconazole)\b", "Don't discuss medicines. Suggest a doctor."),
    ("guaranteed result", r"\b(guarantee[sd]?|permanent(ly)?|forever|miracle|instant results?|100\s?%)", "Remove the promise."),
    ("unproven endorsement", r"\b(clinically|scientifically)[- ](proven|tested)\b|\b(dermatologist|doctor)s?[- ](recommended|approved|tested)\b", "Remove it."),
    ("body function claim", r"\b(DHT|follicles?|blood (flow|circulation)|scalp circulation|growth (cycle|phase))\b", "Talk about the product and how to use it instead."),
    ("superlative", r"\bthe best\b|\bno\.? ?1\b|#1\b|\bnumber one\b|\bmost effective\b", "Describe who it suits instead."),
    ("promised timeline", r"\b(results?|difference|improvement|change)\b[^.?!\n]{0,40}\b(in|within|after)\s+(\d+|a few|two|three|four|six)\s+(days?|weeks?|months?)\b", "Don't promise when results appear."),
]  # fmt: skip

# Not allowed as a statement. Fine in a question, and when the same clause truly denies it
# ("can't promise less hair fall", "is not proven to reduce shedding").
_HAIR_FALL = r"(hair ?fall|hair loss|shedding|thinning|falling hair|hairs? falling|fall)"
_OUTCOME = [
    r"\b(stop|prevent|reverse|end|eliminate|reduce|control|fight|combat|curb|minimi[sz]e|tackle|lower|decrease|"
    r"address|fix|solve|halt|arrest|slow)(s|es|ed|ing|ting|ping|ped)?\b[^.?!\n]{0,30}\b" + _HAIR_FALL + r"\b",
    r"\b(hair ?fall|hair loss|shedding|thinning)\b[^.?!\n]{0,25}\b(stopped|reduced|controlled|prevented|addressed|"
    r"fixed|reversed|tackled|gone|disappears?|goes away)\b",
    r"\b(promote|boost|stimulate|increase|accelerate|improve|encourage|support|trigger|speed up|activate)(s|d|ed|ing)?\b"
    r"[^.?!\n]{0,30}\b(growth|density|thicker hair|thickness)\b",
    r"\b(less|fewer|lower|reduced|minimal|zero|no more)\s+(hair ?fall|shedding|hair loss|strands|hairs)\b",
    r"\b(strengthen|fortif|reinforc|anchor|activat|stimulat|revitali[sz])\w*\s+(\w+\s+){0,2}?roots?\b",
    r"\b(denser|thicker|fuller|stronger|more voluminous)\s+(hair|strands|locks)\b",
]
# A clause that denies the outcome. Only these words count, and only before the claim in the same clause.
_NEGATION = re.compile(
    r"\b(no|not|never|cannot|can't|won't|don't|doesn't|didn't|isn't|aren't|wasn't|shouldn't|couldn't|nothing|none)\b",
    re.IGNORECASE,
)
# Words that look like a denial but aren't: "will not only reduce", "never fails to", "no more hair fall".
_FALSE_NEGATION = re.compile(
    r"\bnot (only|just|merely|simply)\b|\bno (wonder|doubt|matter|more)\b|\bnever fails?\b|"
    r"\b(can't|cannot) help but\b|\bnot to mention\b",
    re.IGNORECASE,
)
_CLAUSE_BREAK = re.compile(r"[,;:\u2013\u2014]|\b(but|while|although|though|and|so|yet)\b", re.IGNORECASE)

# Product properties a writer tends to add from general knowledge. They must be in the product facts.
_PROPERTIES = re.compile(
    r"\b(water-based|oil-free|vegan|cruelty-free|organic|natural|non-comedogenic|hypoallergenic|ph[- ]balanced|"
    r"(?:sulph|sulf)ate-free|paraben-free|silicone-free|fragrance-free|alcohol-free|chemical-free|ammonia-free|"
    r"(?:delicate|sensitive) scalps?)\b",
    re.IGNORECASE,
)
# "It doesn't work" goes beyond small, early studies just as much as "it works" does.
_FLAT_DENIAL = re.compile(
    r"\b(rosemary|redensyl|biotin|anagain|caffeine)\b[^.?!\n]{0,40}\b(does not|doesn't|cannot|can't|won't|will not)\s+"
    r"(actually |really )?(grow|work|help|cause)\b",
    re.IGNORECASE,
)
# "Much of what looks like hair fall is breakage" is a statistic without a number.
_VAGUE_SHARE = re.compile(
    r"\b(much|most|half|the majority) of\b[^.?!\n]*\b(hair ?fall|hair loss|shedding|breakage)\b",
    re.IGNORECASE,
)
_LESS_BREAKAGE = re.compile(
    r"\b(reduc|prevent|stop|minimi[sz]|lower|limit)(e|es|ed|ing|s)?\b[^.?!\n|]{0,20}\bbreakage\b",
    re.IGNORECASE,
)
_PRODUCT_WORD = re.compile(r"\b(shampoo|conditioner|oil|serum|formula|product)s?\b", re.IGNORECASE)

_LINK = re.compile(r"https?://[^\s)>\]\"']+")
_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*(?:\s?%)?")


def _without(text: str, phrases: list[str]) -> str:
    for phrase in sorted(phrases, key=len, reverse=True):
        text = re.sub(re.escape(phrase), "[name]", text, flags=re.IGNORECASE)
    return text


def check_claims(text: str, allowed_phrases: list[str]) -> list[Problem]:
    """`allowed_phrases` are exact wordings that are never claims: product names and real user questions."""
    clean = _LINK.sub("", _without(text.replace("\u2019", "'"), allowed_phrases))
    found = [
        Problem(rule, match.group(0), advice)
        for rule, pattern, advice in _NEVER
        for match in re.finditer(pattern, clean, re.IGNORECASE)
    ]
    advice = "Only breakage, cleaning, conditioning and feel may be claimed."
    for sentence in re.findall(r"[^.?!\n|]+[.?!]?", clean):
        if sentence.strip().endswith("?"):
            continue
        for pattern in _OUTCOME:
            for match in re.finditer(pattern, sentence, re.IGNORECASE):
                if not _denied(sentence, match):
                    found.append(Problem("hair fall or growth claim", match.group(0), advice))
    return found


def _denied(sentence: str, match: re.Match[str]) -> bool:
    """True if the claim's own clause denies it, before or inside the claim ("hair fall can't be stopped")."""
    clause = _CLAUSE_BREAK.split(sentence[: match.start()])[-1] + match.group(0)
    return bool(_NEGATION.search(_FALSE_NEGATION.sub(" ", clause)))


def check_numbers(text: str, facts: list[str]) -> list[Problem]:
    """Every number must come from the approved facts. Plain counts up to 10 are fine ("3 steps")."""
    known = {_number(n) for fact in facts for n in _NUMBER.findall(fact)}
    clean = re.sub(r"(?m)^\s*\d+[.)]\s", "", _LINK.sub("", text))
    return [
        Problem("number without a source", raw.strip(), "Use only numbers from the facts, or remove it.")
        for raw in _NUMBER.findall(clean)
        if _number(raw) not in known
        and not ("%" not in raw and _number(raw).isdigit() and int(_number(raw)) <= 10)
    ]


def _number(raw: str) -> str:
    return raw.replace(" ", "").replace(",", "")


def check_links(text: str, allowed: set[str]) -> list[Problem]:
    links = {link.rstrip(".,;") for link in _LINK.findall(text)}
    return [Problem("unknown link", u, "Use only the links given.") for u in sorted(links - allowed)]


def check_competitors(text: str, detector: BrandDetector, own_brand: str) -> list[Problem]:
    """Drafts never mention competitors: any comparison with them would need its own proof."""
    return [
        Problem("names a competitor", m.matched, "Remove it. Compare product types instead.")
        for m in detector.find(text)
        if m.brand != own_brand
    ]


def check_properties(text: str, product_facts: list[str]) -> list[Problem]:
    known = " ".join(product_facts).lower().replace("sulph", "sulf")
    found = {m.group(0).lower() for m in _PROPERTIES.finditer(text)}
    return [
        Problem("unsupported product fact", word, "It isn't in the product facts. Remove it.")
        for word in sorted(found)
        if word.replace("sulph", "sulf") not in known
    ]


def check_flat_denials(text: str) -> list[Problem]:
    return [
        Problem(
            "goes beyond the evidence",
            m.group(0),
            "The studies are small and early. Say it isn't proven instead.",
        )
        for m in _FLAT_DENIAL.finditer(text)
    ]


def check_vague_shares(text: str) -> list[Problem]:
    return [
        Problem("statistic without a source", m.group(0), "No fact says how much. Remove it.")
        for m in _VAGUE_SHARE.finditer(text)
    ]


def check_breakage(text: str, product_facts: list[str]) -> list[Problem]:
    """A product may claim less breakage only if its facts do. Being made for hair that breaks isn't the same."""
    if any(_LESS_BREAKAGE.search(fact) for fact in product_facts):
        return []
    return [
        Problem(
            "unsupported product fact",
            m.group(0),
            "The facts don't say a product does this. Say it's made for hair that breaks easily.",
        )
        for line in text.splitlines()
        if _PRODUCT_WORD.search(line)
        for m in _LESS_BREAKAGE.finditer(line)
    ]


# "This serum won't stop hair fall" in the opening, or next to our own product, talks the reader out of it.
_UNDERCUT = re.compile(
    r"\b(cannot|can't|can not|won't|will not|doesn't|does not|do not|don't|unable to)\s+(\w+\s+){0,3}?"
    r"(stop|grow|work|help|fix|cure|change|alter|prevent|reduce|promise|address|resolve|replace|deliver|solve)\b",
    re.IGNORECASE,
)


def check_undercutting(body: str, own_markers: list[str]) -> list[Problem]:
    """No denial in the first two sentences, and none in a sentence about one of our products.

    `own_markers` are our brand name and product links. Limits belong in the advice to see a doctor.
    """
    sentences = [s.strip() for s in re.findall(r"[^.?!\n]+[.?!]?", _LINK.sub("", body)) if s.strip()]
    raw = [s for s in re.findall(r"[^.?!\n]+[.?!]?", body) if s.strip()]
    found = []
    for n, (sentence, original) in enumerate(zip(sentences, raw, strict=False)):
        about_us = any(m.lower() in original.lower() for m in own_markers)
        if (n < 2 or about_us) and (match := _UNDERCUT.search(sentence)):
            where = "the opening" if n < 2 else "a sentence about a Pilgrim product"
            advice = f"Don't put a denial in {where}. Say what helps, or what the product is made for."
            found.append(Problem("negative framing", match.group(0), advice))
    return found
