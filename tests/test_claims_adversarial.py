"""Sentences written to get past the claim checker. Each one fooled an earlier version or a reviewer."""

from __future__ import annotations

import pytest

from geo.checks import check_claims
from geo.config import load_products
from geo.pipeline.opportunities import HIDDEN_REASON, checked_reason

NAMES = ["Spanish Rosemary Anti-Hairfall Oil", "RootActive Anti-Hairfall Serum"]


@pytest.mark.parametrize(
    "text",
    [
        "This serum will not only reduce hair fall but also add shine.",
        "It reduces hair fall and breakage.",
        "Without fail, this oil controls hair fall.",
        "This shampoo strengthens roots so fewer strands fall out.",
        "Expect visibly denser hair.",
        "It doesn't tangle, and it reduces hair fall.",
        "No wonder this oil reduces shedding.",
        "It never fails to stop hair fall.",
        "Say goodbye to dryness and hello to no more hair fall.",
        "With this oil, hair fall can be addressed at home.",
        "It helps slow down falling hair.",
        "It is gentle, yet it fights hair loss.",
        "Use it daily for thicker hair.",
    ],
)
def test_disguised_claims_are_flagged(text: str) -> None:
    assert check_claims(text, NAMES), text


@pytest.mark.parametrize(
    "text",
    [
        "This can't promise less hair fall.",
        "It is made to reduce breakage from combing.",
        "It is not proven to reduce shedding.",
        "No oil can stop hair fall that has a medical cause.",
        "Hair fall cannot be stopped by a shampoo alone.",
        "A cosmetic serum won't reduce hair loss, but it is light on the scalp.",
        "Try the Spanish Rosemary Anti-Hairfall Oil on dry ends.",
        "The RootActive Anti-Hairfall Serum is used on a clean, dry scalp.",
        "Why does my hair fall more in winter?",
    ],
)
def test_true_denials_and_plain_wording_pass(text: str) -> None:
    assert check_claims(text, NAMES) == [], text


def test_opportunity_reasons_get_the_same_check() -> None:
    products = load_products().approved
    question = "How can I stop severe hair breakage and fall?"
    claim = "Directly helps stop hair breakage and fall using our rosemary range."
    assert checked_reason(claim, question, products) == HIDDEN_REASON
    plain = "Recommends our anti-hair fall shampoos."
    assert checked_reason(plain, question, products) == plain
