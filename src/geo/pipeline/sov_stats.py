"""Statistics read from stored share-of-voice answers. No model calls, so they can be recomputed any time.

- Wilson interval: with 20 questions, 5 of 20 could easily be 3 or 8 next week by chance. The 95% range says
  how far apart two weeks must be before the change means something.
- Other brands: untracked brands the AI names, found by the same rules as the tracked ones.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from geo.brands import BrandDetector
from geo.db import Db

Z_95 = 1.959964


def wilson(successes: int, total: int, z: float = Z_95) -> tuple[float, float]:
    """95% Wilson score interval for a proportion. Stays inside 0 to 1 and works at 0 of 20."""
    if total <= 0:
        return 0.0, 1.0
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return max(0.0, centre - half), min(1.0, centre + half)


@dataclass(frozen=True)
class OtherBrand:
    run_date: date
    model: str
    grounded: bool
    brand: str
    answers_naming: int
    total_answers: int
    questions_naming: int


def count_other_brands(db: Db, detector: BrandDetector) -> list[OtherBrand]:
    """How often each untracked brand is named, per trend measurement and model. Most named first."""
    with db.connection() as conn:
        answers = conn.execute(
            "SELECT m.run_date, a.model, a.grounded, a.question_id, a.answer "
            "FROM sov_answers a JOIN sov_measurements m ON m.id = a.measurement_id WHERE m.kind = 'trend'"
        ).fetchall()
    totals: dict[tuple[date, str, bool], int] = {}
    named: dict[tuple[date, str, bool, str], list[str]] = {}
    for a in answers:
        key = (a["run_date"], a["model"], a["grounded"])
        totals[key] = totals.get(key, 0) + 1
        for mention in detector.find(a["answer"]):
            named.setdefault((*key, mention.brand), []).append(a["question_id"])
    rows = [
        OtherBrand(
            day, model, grounded, brand, len(questions), totals[(day, model, grounded)], len(set(questions))
        )
        for (day, model, grounded, brand), questions in named.items()
    ]
    return sorted(rows, key=lambda r: (r.run_date, r.grounded, r.model, -r.answers_naming, r.brand))
