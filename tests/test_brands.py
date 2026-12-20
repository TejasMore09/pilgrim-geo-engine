from __future__ import annotations

from typing import Any

import pytest
import yaml

from geo.brands import BrandDetector
from geo.config import load_brands
from geo.settings import ROOT

DETECTOR = BrandDetector(load_brands())
CASES = yaml.safe_load((ROOT / "evals" / "brand_sentences.yaml").read_text(encoding="utf-8"))["cases"]


def names(text: str) -> list[str]:
    return [m.brand for m in DETECTOR.find(text)]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["text"][:45])
def test_labelled_sentences(case: dict[str, Any]) -> None:
    assert sorted(names(case["text"])) == sorted(case["brands"])


def test_each_brand_counts_once_per_answer() -> None:
    assert names("Mamaearth shampoo, Mamaearth oil and mamaearth serum") == ["Mamaearth"]


def test_brand_inside_a_link_is_not_a_mention() -> None:
    assert names("Source: https://mamaearth.in/product/onion-shampoo") == []


def test_context_in_another_paragraph_does_not_count() -> None:
    assert names("I love this shampoo.\n\nPlum is also a fruit.\n\nUse a serum at night.") == []


def test_table_rows_and_bold_names_count() -> None:
    assert names("| **Plum** | Rice & peptide shampoo | ₹450 |") == ["Plum"]
