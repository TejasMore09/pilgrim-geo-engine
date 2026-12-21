"""Schema.org JSON-LD for a draft, so search engines and AI assistants can read the page's structure.

FAQ drafts become an FAQPage: the main question with the opening as its answer, then each ### heading with the
text under it. Blog and comparison drafts become an Article. Built from the draft text, no model calls.
"""

from __future__ import annotations

import re
from typing import Any

PUBLISHER = "Pilgrim"


def json_ld(format: str, title: str, question: str, body_md: str) -> dict[str, Any]:
    blocks = _sections(body_md)
    opening = blocks[0][1] if blocks and blocks[0][0] is None else ""
    if format == "faq":
        pairs = [(question, opening)] + [(h, text) for h, text in blocks if h and h.endswith("?") and text]
        return {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                for q, a in pairs
                if a
            ],
        }
    return {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": title[:110],
        "description": _shorten(opening, 300),
        "about": question,
        "inLanguage": "en-IN",
        "publisher": {"@type": "Organization", "name": PUBLISHER},
    }


def _sections(body_md: str) -> list[tuple[str | None, str]]:
    """(heading, plain text) pairs. The text before the first heading has heading None."""
    sections: list[tuple[str | None, str]] = []
    heading: str | None = None
    lines: list[str] = []
    for line in body_md.splitlines():
        if match := re.match(r"#{2,4}\s+(.*)", line):
            sections.append((heading, _plain("\n".join(lines))))
            heading, lines = _plain(match.group(1)), []
        else:
            lines.append(line)
    sections.append((heading, _plain("\n".join(lines))))
    return [s for s in sections if s[0] or s[1]]


def _plain(markdown: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", markdown)  # keep link text
    text = re.sub(r"^\s*\|.*\|\s*$", "", text, flags=re.MULTILINE)  # tables don't read as prose
    text = re.sub(r"[*_`]+", "", text)
    text = re.sub(r"^\s*[-+]\s+", "", text, flags=re.MULTILINE)
    return " ".join(text.split())


def _shorten(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(". ", 1)[0]
    return cut if cut.endswith(".") else cut + "."
