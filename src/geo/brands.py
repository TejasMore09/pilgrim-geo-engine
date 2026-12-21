"""Find which tracked brands an AI answer mentions. Plain code, no LLM, so a rerun gives the same result.

Clear names ("Mamaearth") count anywhere. Names that are also ordinary words ("Plum", "WOW",
"Minimalist", "Pilgrim") count only with the brand's capitalisation and brand context close by.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from geo.config import Brand, BrandConfig

# How far to look on each side of an ambiguous name for brand context.
WINDOW = 90


@dataclass(frozen=True)
class Mention:
    brand: str
    matched: str


def _words(phrases: list[str], flags: int = re.IGNORECASE) -> re.Pattern[str] | None:
    if not phrases:
        return None
    # Longest first, and spaces match any whitespace, so "Derma  Co" across a line break still counts.
    parts = sorted((re.escape(p).replace(r"\ ", r"\s+") for p in phrases), key=len, reverse=True)
    return re.compile(rf"(?<![\w])(?:{'|'.join(parts)})(?![\w])", flags)


class BrandDetector:
    def __init__(self, config: BrandConfig, brands: list[Brand] | None = None) -> None:
        """Looks for the tracked brands, or for `brands` if given."""
        self._brands = config.brands if brands is None else brands
        self._clear = {b.name: _words(b.aliases) for b in self._brands}
        self._ambiguous = {b.name: _words(b.ambiguous, flags=0) for b in self._brands}
        # Plurals count as context too: "shampoos", "oils".
        self._product = re.compile(
            rf"(?<![\w])(?:{'|'.join(re.escape(w) for w in config.product_words)})s?(?![\w])", re.IGNORECASE
        )

    def find(self, text: str) -> list[Mention]:
        """One mention per brand, in config order. `matched` is the text that triggered it."""
        clean = _strip_urls(text)
        found: list[Mention] = []
        for brand in self._brands:
            matched = self._clear_match(brand, clean) or self._ambiguous_match(brand, clean)
            if matched:
                found.append(Mention(brand.name, " ".join(matched.split())))
        return found

    def _clear_match(self, brand: Brand, text: str) -> str | None:
        pattern = self._clear[brand.name]
        match = pattern.search(text) if pattern else None
        return match.group(0) if match else None

    def _ambiguous_match(self, brand: Brand, text: str) -> str | None:
        pattern = self._ambiguous[brand.name]
        if pattern is None:
            return None
        for match in pattern.finditer(text):
            if self._is_brand(brand, text, match):
                return match.group(0)
        return None

    def _is_brand(self, brand: Brand, text: str, match: re.Match[str]) -> bool:
        before, after = text[: match.start()], text[match.end() :]
        if after.startswith("!"):  # "Wow! That works"
            return False
        previous = re.search(r"([\w-]+)[\s*_]+$", before)
        following = re.match(r"[\s*_]+([\w-]+)", after)
        if previous and previous.group(1).lower() in brand.not_before:
            return False
        if following and following.group(1).lower() in brand.not_after:
            return False
        nearby = _same_block(before[-WINDOW:], last=True) + " " + _same_block(after[:WINDOW], last=False)
        return bool(self._product.search(nearby)) or self._other_brand_near(brand, nearby)

    def _other_brand_near(self, brand: Brand, nearby: str) -> bool:
        return any(
            pattern.search(nearby) for name, pattern in self._clear.items() if pattern and name != brand.name
        )


def untracked_brands(config: BrandConfig) -> BrandDetector:
    """Only the untracked brands."""
    return BrandDetector(config, config.other_brands)


def every_brand(config: BrandConfig) -> BrandDetector:
    """Tracked and untracked brands: for checking that content names no other brand."""
    return BrandDetector(config, config.brands + config.other_brands)


def _same_block(text: str, last: bool) -> str:
    """Context from a different paragraph says nothing about this word."""
    parts = re.split(r"\n\s*\n", text)
    return parts[-1] if last else parts[0]


def _strip_urls(text: str) -> str:
    """A brand name inside a link address is a citation, not a mention; those are counted separately."""
    return re.sub(r"https?://\S+", " ", text)
