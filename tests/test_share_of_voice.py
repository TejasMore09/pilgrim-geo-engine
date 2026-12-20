from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

import pytest

from geo.brands import BrandDetector
from geo.config import BuyerQuestions, load_brands
from geo.db import Db
from geo.llm import Answer, ApiError, QuotaExhaustedError, Source
from geo.pipeline.runs import RunActiveError, RunContext, StepResult, run_steps, start_run
from geo.pipeline.share_of_voice import Series, domain_of, measure, rescan, score_brands

BRANDS = load_brands()
DETECTOR = BrandDetector(BRANDS)
QUESTIONS = BuyerQuestions.model_validate(
    {
        "questions": [
            {"id": "q1", "text": "Which shampoo is best?"},
            {"id": "q2", "text": "Which oil is best?"},
        ]
    }
)
DAY = date(2026, 12, 20)


def series(ask: Callable[[str], Answer], key: str = "fake", grounded: bool = False) -> Series:
    return Series(key, f"{key} model", grounded, 1 if grounded else 3, key, ask)


def run(ctx: RunContext, *items: Series, **kwargs: Any) -> StepResult:
    return measure(ctx, QUESTIONS, DETECTOR, BRANDS.names, list(items), **{"day": DAY, **kwargs})


def scores(db: Db) -> list[dict[str, Any]]:
    with db.connection() as conn:
        return conn.execute("SELECT * FROM share_of_voice ORDER BY run_date, model, brand").fetchall()


@pytest.fixture
def ctx(db: Db) -> RunContext:
    return start_run(db, "cli")


# ---------- scoring ----------


def test_majority_of_repeats_decides_and_one_off_mentions_do_not_count() -> None:
    answers = [
        ("q1", {"Plum"}),
        ("q1", {"Plum"}),
        ("q1", set()),
        ("q2", {"Plum"}),
        ("q2", set()),
        ("q2", set()),
        ("q3", {"Plum"}),
        ("q3", {"Plum"}),
        ("q3", {"Plum"}),
    ]
    plum, pilgrim, everything = score_brands(answers, ["Plum", "Pilgrim"])
    assert (plum.questions_mentioning, plum.total_questions) == (2, 3)
    assert (plum.raw_mentions, plum.raw_answers) == (6, 9)
    assert plum.stability == pytest.approx(1 / 3)
    assert (pilgrim.questions_mentioning, pilgrim.stability) == (0, None)
    assert everything.stability == pytest.approx(1 / 3)


# ---------- measuring ----------


def test_second_run_the_same_day_asks_nothing_and_changes_nothing(db: Db, ctx: RunContext) -> None:
    calls: list[str] = []

    def ask(question: str) -> Answer:
        calls.append(question)
        return Answer("Try Mamaearth shampoo.", 10)

    first = run(ctx, series(ask))
    before = scores(db)
    second = run(ctx, series(ask))
    assert first.counts["new_answers"] == 6
    assert len(calls) == 6
    assert second.skipped and second.counts["new_answers"] == 0
    assert scores(db) == before


def test_next_week_adds_a_new_date_and_keeps_the_old_one(db: Db, ctx: RunContext) -> None:
    ask = series(lambda _: Answer("Try Mamaearth shampoo.", 10))
    run(ctx, ask)
    run(ctx, ask, day=date(2026, 12, 27))
    assert {r["run_date"] for r in scores(db)} == {DAY, date(2026, 12, 27)}


def test_interrupted_run_keeps_its_answers_and_resumes(db: Db, ctx: RunContext) -> None:
    calls = 0

    def limited(_: str) -> Answer:
        nonlocal calls
        calls += 1
        if calls == 4:
            raise QuotaExhaustedError("daily limit")
        return Answer("Try Mamaearth shampoo.", 10)

    first = run(ctx, series(limited))
    assert (first.counts["new_answers"], first.counts["missing_answers"]) == (3, 3)
    assert "stopped with 3 calls left" in first.errors[0]
    second = run(ctx, series(limited))
    assert (second.counts["new_answers"], second.counts["missing_answers"]) == (3, 0)


@pytest.mark.parametrize("error", [ApiError("server error"), TypeError("odd reply"), KeyError("choices")])
def test_one_failed_question_does_not_stop_the_others(ctx: RunContext, error: Exception) -> None:
    def ask(question: str) -> Answer:
        if "oil" in question:
            raise error
        return Answer("Try Mamaearth shampoo.", 10)

    result = run(ctx, series(ask))
    assert (result.counts["new_answers"], len(result.errors)) == (3, 3)


def test_unfinished_citations_sample_does_not_hold_up_the_trend(db: Db, ctx: RunContext) -> None:
    def no_quota(_: str) -> Answer:
        raise QuotaExhaustedError("daily limit")

    run(ctx, series(lambda _: Answer("Plum shampoo.", 1)), series(no_quota, "search", grounded=True))
    with db.connection() as conn:
        assert conn.execute("SELECT status FROM sov_measurements").fetchall() == [{"status": "complete"}]


def test_citations_can_be_finished_later_for_an_earlier_date(db: Db, ctx: RunContext) -> None:
    first = run(ctx, series(lambda _: Answer("Plum shampoo.", 1)))
    answer = Answer("Plum shampoo.", 1, [Source("https://www.nykaa.com/a", True)])
    run(ctx, series(lambda _: answer, "search", grounded=True), measurement_id=first.counts["measurement_id"])
    with db.connection() as conn:
        rows = conn.execute("SELECT domain, cited FROM sov_citations").fetchall()
    assert rows == [{"domain": "nykaa.com", "cited": True}] * 2
    assert {r["run_date"] for r in scores(db)} == {DAY}


def test_check_measurement_stays_out_of_the_trend(db: Db, ctx: RunContext) -> None:
    ask = series(lambda _: Answer("Plum shampoo.", 1))
    run(ctx, ask)
    before = scores(db)
    assert run(ctx, ask, kind="check").counts["new_answers"] == 6
    assert scores(db) == before


def test_changed_questions_cannot_mix_into_the_same_measurement(ctx: RunContext) -> None:
    ask = series(lambda _: Answer("Plum shampoo.", 1))
    run(ctx, ask)
    changed = BuyerQuestions.model_validate({"questions": [{"id": "q1", "text": "Something different?"}]})
    with pytest.raises(ValueError, match="changed"):
        measure(ctx, changed, DETECTOR, BRANDS.names, [ask], day=DAY)


def test_rescan_applies_new_rules_without_asking_again(db: Db, ctx: RunContext) -> None:
    run(ctx, series(lambda _: Answer("Try Mamaearth shampoo.", 1)))
    with db.connection() as conn:
        conn.execute("DELETE FROM sov_mentions")
    assert rescan(db, DETECTOR, BRANDS.names) == 6
    assert rescan(db, DETECTOR, BRANDS.names) == 0
    assert next(r for r in scores(db) if r["brand"] == "Mamaearth")["answers_mentioning"] == 2


def test_domain_of() -> None:
    assert domain_of("https://www.Nykaa.com/x?y=1") == "nykaa.com"


# ---------- run bookkeeping ----------


def test_failed_step_is_recorded_and_later_steps_still_run(db: Db, ctx: RunContext) -> None:
    def broken(_: RunContext) -> StepResult:
        raise RuntimeError("no network")

    assert run_steps(ctx, {"a": broken, "b": lambda _: StepResult(counts={"n": 1})}) == "partial"
    with db.connection() as conn:
        rows = conn.execute("SELECT step, status, errors FROM run_steps ORDER BY step").fetchall()
    assert [(r["step"], r["status"]) for r in rows] == [("a", "failed"), ("b", "succeeded")]
    assert "no network" in rows[0]["errors"][0]


def test_second_run_waits_unless_the_first_one_died(db: Db, ctx: RunContext) -> None:
    with pytest.raises(RunActiveError):
        start_run(db, "cli")
    with db.connection() as conn:
        conn.execute("UPDATE runs SET heartbeat_at = now() - interval '1 hour'")
    assert start_run(db, "cli").run_id != ctx.run_id
