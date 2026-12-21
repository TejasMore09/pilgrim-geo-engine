from __future__ import annotations

import pytest

from geo.brands import BrandDetector, every_brand
from geo.checks import (
    check_breakage,
    check_claims,
    check_competitors,
    check_flat_denials,
    check_links,
    check_numbers,
    check_properties,
    check_undercutting,
    check_vague_shares,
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
        "It helps reduce hair fall caused by breakage.",
    ],
)
def test_claims_are_caught(text: str) -> None:
    assert check_claims(text, NAMES)


@pytest.mark.parametrize(
    "text",
    [
        "It cleans the scalp and leaves hair soft.",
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
        ("Rosemary itself does not cause shedding.", True),
        ("Rosemary oil has not been shown to grow hair.", False),
        ("Rosemary oil is not proven to work for everyone.", False),
    ],
)
def test_evidence_is_not_overstated_the_other_way(text: str, flagged: bool) -> None:
    assert bool(check_flat_denials(text)) is flagged


def test_a_share_without_a_source_is_flagged() -> None:
    assert check_vague_shares("Much of what looks like hair fall is actually strand breakage.")
    assert not check_vague_shares("Squeeze most of the water out before you comb.")


def test_less_breakage_needs_a_product_fact() -> None:
    claim = "An oil can soften strands and help reduce breakage."
    assert check_breakage(claim, ["Aimed at hair fall caused by breakage"])
    assert check_breakage("| Protein formulas | Conditions and helps reduce breakage |", [])
    assert not check_breakage(claim, ["Easier to comb, which helps reduce breakage"])
    assert not check_breakage("Combing from the ends helps reduce breakage.", [])
    assert not check_breakage("This shampoo is aimed at hair fall caused by breakage.", [])


def test_scalp_type_needs_a_product_fact() -> None:
    assert check_properties("Suits delicate scalps.", ["Listed as suitable for all hair types"])


def test_untracked_brands_are_refused_in_drafts_too() -> None:
    detector = every_brand(load_brands())
    assert [
        p.text for p in check_competitors("Unlike Biotique shampoo, this one is mild.", detector, "Pilgrim")
    ] == ["Biotique"]
    assert check_competitors("I trekked across the Himalaya with this shampoo.", detector, "Pilgrim") == []


OWN = ["Pilgrim", "https://discoverpilgrim.com/products/oil"]


def test_negative_openings_and_denials_about_our_products_are_flagged() -> None:
    assert check_undercutting("You cannot stop shedding completely. Here is what helps.", OWN)
    body = "Gentle care helps. Use a wide comb.\n\nThe [oil](https://discoverpilgrim.com/products/oil) will not alter shedding."
    assert check_undercutting(body, OWN)


def test_limits_in_the_doctor_advice_and_unproven_evidence_pass() -> None:
    body = (
        "Gentle washing and conditioning help. Rosemary oil isn't proven, but it is popular.\n\n"
        "Cosmetics cannot resolve health problems, so see a doctor for sudden hair fall."
    )
    assert check_undercutting(body, OWN) == []


def test_positive_wording_from_the_facts_passes() -> None:
    conditioner = ["Made to untangle and smooth hair so it is easier to comb, which helps reduce breakage"]
    text = (
        "It is made for weak, dry strands. It softens dry lengths. "
        "The conditioner is designed to reduce breakage from combing."
    )
    assert check_claims(text, NAMES) == []
    assert check_breakage(text, conditioner) == []
