from __future__ import annotations

import pytest

from geo.brands import BrandDetector
from geo.checks import (
    check_claims,
    check_competitors,
    check_flat_denials,
    check_links,
    check_numbers,
    check_properties,
)
from geo.config import load_brands

NAMES = ["Redensyl & Anagain Hairfall Control Shampoo"]


@pytest.mark.parametrize(
    "text",
    [
        "This serum cures hair fall.",
        "It regrows hair on the crown.",
        "Re-growth takes patience.",
        "You will see new hair soon.",
        "This oil stops hair fall.",
        "It helps reduce your daily hair fall.",
        "Rosemary promotes hair growth.",
        "It can boost hair density.",
        "It treats thinning.",
        "A good option if you have alopecia.",
        "Works like minoxidil.",
        "Clinically proven formula.",
        "It wakes up the follicles.",
        "Expect visible results in 4 weeks.",
        "This is the best shampoo.",
        "No shampoo cures hair fall.",
    ],
)
def test_claims_are_caught(text: str) -> None:
    assert check_claims(text, NAMES)


@pytest.mark.parametrize(
    "text",
    [
        "It cleans the scalp and leaves hair soft.",
        "It helps reduce hair fall caused by breakage.",
        "How can I reduce hair fall?",
        "No shampoo can promise to stop hair fall.",
        "Try the Redensyl & Anagain Hairfall Control Shampoo.",
        "It suits coloured or chemically treated hair.",
        "It is sold as a hair growth serum.",
        "See a doctor if hair fall is sudden or patchy.",
    ],
)
def test_ordinary_cosmetic_wording_passes(text: str) -> None:
    assert check_claims(text, NAMES) == []


def test_numbers_must_come_from_the_facts() -> None:
    facts = ["Contains 3% Redensyl", "Losing 50 to 100 hairs a day is normal", "Sold in 200 ml bottles"]
    assert check_numbers("With 3% Redensyl in 200 ml. 3 steps. 50 to 100 hairs.\n1. Wash", facts) == []
    wrong = check_numbers("It has 5% Redensyl and 92% less breakage for 499 rupees.", facts)
    assert [p.text for p in wrong] == ["5%", "92%", "499"]


def test_only_given_links_are_allowed() -> None:
    allowed = {"https://a.com/x"}
    assert check_links("See [a](https://a.com/x).", allowed) == []
    assert len(check_links("See [a](https://b.com/y).", allowed)) == 1


def test_competitors_are_refused_and_our_brand_is_fine() -> None:
    detector = BrandDetector(load_brands())
    assert check_competitors("Pilgrim shampoo is one option.", detector, "Pilgrim") == []
    assert len(check_competitors("Unlike Mamaearth shampoo, this one is mild.", detector, "Pilgrim")) == 1


def test_product_properties_must_be_in_the_facts() -> None:
    facts = ["Sulfate-free", "Described by the brand as lightweight"]
    assert check_properties("A sulphate-free wash.", facts) == []
    assert [p.text for p in check_properties("A water-based, vegan serum.", facts)] == [
        "vegan",
        "water-based",
    ]


@pytest.mark.parametrize(
    ("text", "flagged"),
    [
        ("Rosemary oil does not grow hair.", True),
        ("Rosemary doesn't really work.", True),
        ("Rosemary oil has not been shown to grow hair.", False),
        ("Rosemary oil is not proven to work for everyone.", False),
    ],
)
def test_evidence_is_not_overstated_the_other_way(text: str, flagged: bool) -> None:
    assert bool(check_flat_denials(text)) is flagged
