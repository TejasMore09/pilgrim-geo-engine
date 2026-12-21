from __future__ import annotations

import pytest

from geo.brands import untracked_brands
from geo.config import load_brands
from geo.db import Db
from geo.pipeline.sov_stats import count_other_brands, wilson


@pytest.mark.parametrize(
    ("k", "n", "low", "high"),
    [(5, 20, 0.112, 0.469), (0, 20, 0.0, 0.161), (20, 20, 0.839, 1.0), (16, 20, 0.584, 0.919)],
)
def test_wilson_interval_matches_known_values(k: int, n: int, low: float, high: float) -> None:
    assert wilson(k, n) == pytest.approx((low, high), abs=0.001)


def test_wilson_with_no_answers_says_nothing_is_known() -> None:
    assert wilson(0, 0) == (0.0, 1.0)


def test_other_brands_are_counted_from_stored_answers(db: Db) -> None:
    answers = [
        ("q01", 1, "Try Biotique or Himalaya shampoo."),
        ("q01", 2, "Biotique shampoo is mild."),
        ("q02", 1, "Mamaearth and Pilgrim are tracked, not other brands."),
        ("q02", 2, "I trekked across the Himalaya with a hair oil."),
    ]
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO sov_measurements (run_date, kind, question_set, status) VALUES ('2026-12-20', 'trend', 's', 'complete')"
        )
        for question, repeat, text in answers:
            conn.execute(
                "INSERT INTO sov_answers (measurement_id, series, model, grounded, question_id, question, repeat, answer) "
                "VALUES (1, 's', 'm', false, %s, 'Which?', %s, %s)",
                (question, repeat, text),
            )
    rows = count_other_brands(db, untracked_brands(load_brands()))
    assert [(r.brand, r.answers_naming, r.total_answers, r.questions_naming) for r in rows] == [
        ("Biotique", 2, 4, 1),
        ("Himalaya", 1, 4, 1),
    ]
