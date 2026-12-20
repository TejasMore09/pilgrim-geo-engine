from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
from pydantic import BaseModel

from geo.db import Db
from geo.llm import ApiError, Gemini, QuotaExhaustedError
from geo.pipeline.extract import Extraction, Item, extract, read_batch, stands_alone, worth_reading
from geo.pipeline.group import Decision, Decisions, group
from geo.pipeline.runs import RunContext, start_run
from geo.pipeline.specifics import SpecificsFinder, could_match

NOW = datetime.now(UTC)

# Directions chosen so that a-b is very similar, a-c is borderline, and d is unrelated.
VECTORS = {"a": [1.0, 0.0, 0.0], "b": [0.98, 0.199, 0.0], "c": [0.93, 0.0, 0.3676], "d": [0.0, 1.0, 0.0]}


class FakeGemini:
    """Answers each kind of structured request with a canned reply, or raises it."""

    def __init__(self, **replies: Any) -> None:
        self.replies = replies
        self.calls: list[str] = []

    def generate_model(self, model: str, prompt: str, output: type[BaseModel], **_: Any) -> Any:
        self.calls.append(output.__name__)
        reply = self.replies[output.__name__]
        reply = reply(prompt) if callable(reply) else reply
        if isinstance(reply, Exception):
            raise reply
        return reply

    def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        return [VECTORS.get(t[0].lower(), [0.0, 0.0, 1.0]) for t in texts]


def fake(**replies: Any) -> Gemini:
    return cast(Gemini, FakeGemini(**replies))


def item(number: int, question: str = "Does rosemary oil help?", **changes: Any) -> Item:
    values: dict[str, Any] = {"kind": "question", "topic": "rosemary", "brands": [], "ingredients": []}
    return Item(comment=number, question=question, **{**values, **changes})


@pytest.fixture
def ctx(db: Db) -> RunContext:
    with db.connection() as conn:
        conn.execute("INSERT INTO videos (video_id, source, query) VALUES ('v', 'youtube', 'q')")
    return start_run(db, "cli")


def add_comment(db: Db, cid: str, body: str = "does rosemary oil help my hair", age: int = 0) -> None:
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO comments (comment_id, source, video_id, url, body, published_at) "
            "VALUES (%s, 'youtube', 'v', 'https://youtu.be/' || %s, %s, %s)",
            (cid, cid, body, NOW - timedelta(days=age)),
        )


def add_signal(db: Db, cid: str, question: str, age: int = 0) -> None:
    add_comment(db, cid, age=age)
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO signals (comment_id, position, kind, question, topic) VALUES (%s, 1, 'question', %s, 'other')",
            (cid, question),
        )


def rows(db: Db, sql: str) -> list[dict[str, Any]]:
    with db.connection() as conn:
        return conn.execute(sql).fetchall()  # type: ignore[arg-type]


# ---------- extraction ----------


@pytest.mark.parametrize(
    ("text", "keep"),
    [
        ("Does rosemary oil work for hair fall?", True),
        ("baal bahut jhad rahe hain kya karu", True),
        ("बाल झड़ना कैसे बंद करें", True),
        ("Nice video", False),
        ("Hair fall cure, WhatsApp 9876543210 now", False),
        ("Love this song so much yaar", False),
    ],
)
def test_rules_drop_noise_and_keep_hair_questions(text: str, keep: bool) -> None:
    assert worth_reading(text) is keep


@pytest.mark.parametrize(
    ("question", "keep"),
    [
        ("Can this hair product be applied daily?", False),
        ("Why does this shampoo make hair dry?", False),
        ("Why is hair fall increasing after using the product?", False),
        ("How often should I use it?", False),
        ("Is it safe to oil hair overnight?", True),
        ("Does rosemary oil help with hair fall?", True),
        ("Is it normal to lose hair while shampooing?", True),
    ],
)
def test_questions_must_make_sense_without_the_video(question: str, keep: bool) -> None:
    assert stands_alone(question) is keep


def test_unusable_items_are_dropped() -> None:
    reply = Extraction(
        items=[item(9), item(1, "Hair?"), item(1), item(1), item(1), item(2, topic="made up topic")]
    )
    kept = read_batch(fake(Extraction=reply), "m", ["one", "two"])
    assert [(i.comment, i.topic) for i in kept] == [(1, "rosemary"), (1, "rosemary"), (2, "other")]


def test_each_comment_is_read_once(db: Db, ctx: RunContext) -> None:
    add_comment(db, "c1")
    add_comment(db, "c2", "Nice video")
    gemini = fake(Extraction=Extraction(items=[item(1)]))
    first = extract(ctx, gemini, "m")
    second = extract(ctx, gemini, "m")
    assert (first.counts["signals_new"], first.counts["comments_filtered_by_rules"]) == (1, 1)
    assert (second.counts["signals_new"], second.counts["comments_read_by_llm"]) == (0, 0)
    assert len(rows(db, "SELECT 1 FROM signals")) == 1


@pytest.mark.parametrize("error", [ApiError("server error"), QuotaExhaustedError("daily limit")])
def test_failed_batch_is_retried_next_run(db: Db, ctx: RunContext, error: Exception) -> None:
    add_comment(db, "c1")
    failed = extract(ctx, fake(Extraction=error), "m")
    assert failed.errors and failed.counts["comments_left"] == 1
    assert extract(ctx, fake(Extraction=Extraction(items=[item(1)])), "m").counts["signals_new"] == 1


# ---------- grouping ----------


def test_similar_questions_share_a_group_and_others_do_not(db: Db, ctx: RunContext) -> None:
    add_signal(db, "c1", "A first question?", age=3)
    add_signal(db, "c2", "B nearly the same?", age=2)
    add_signal(db, "c3", "D something else?", age=1)
    result = group(ctx, fake(), "m", "e")
    assert (result.counts["groups_new"], result.counts["signals_grouped"]) == (2, 3)
    assert [r["match_method"] for r in rows(db, "SELECT match_method FROM signals ORDER BY id")] == [
        "new",
        "similar",
        "new",
    ]


@pytest.mark.parametrize(("match", "groups"), [(1, 1), (0, 2)])
def test_borderline_questions_go_to_the_judge(db: Db, ctx: RunContext, match: int, groups: int) -> None:
    add_signal(db, "c1", "A first question?", age=2)
    group(ctx, fake(), "m", "e")
    add_signal(db, "c2", "C borderline question?", age=1)
    judge = Decisions(decisions=[Decision(item=1, difference="", match=match)])
    group(ctx, fake(Decisions=judge), "m", "e")
    assert len(rows(db, "SELECT 1 FROM question_groups")) == groups


def test_group_ids_survive_later_runs(db: Db, ctx: RunContext) -> None:
    add_signal(db, "c1", "A first question?", age=2)
    group(ctx, fake(), "m", "e")
    before = rows(db, "SELECT id, question FROM question_groups")
    add_signal(db, "c2", "B nearly the same?", age=1)
    assert group(ctx, fake(), "m", "e").counts["groups_new"] == 0
    assert rows(db, "SELECT id, question FROM question_groups") == before
    assert group(ctx, fake(), "m", "e").counts["signals_grouped"] == 0


def test_judge_failure_leaves_the_question_for_next_time(db: Db, ctx: RunContext) -> None:
    add_signal(db, "c1", "A first question?", age=2)
    group(ctx, fake(), "m", "e")
    add_signal(db, "c2", "C borderline question?", age=1)
    result = group(ctx, fake(Decisions=ApiError("down")), "m", "e")
    assert "1 questions not grouped" in result.errors[0]
    assert len(rows(db, "SELECT 1 FROM signals WHERE group_id IS NULL")) == 1


def test_group_gets_its_most_typical_wording_as_a_permanent_title(db: Db, ctx: RunContext) -> None:
    add_signal(db, "c1", "B wording?", age=9)
    for n in range(2, 5):
        add_signal(db, f"c{n}", "A wording?", age=n)
    assert group(ctx, fake(), "m", "e").counts["groups_titled"] == 1
    title = [{"id": 1, "question": "A wording?"}]
    assert rows(db, "SELECT id, question FROM question_groups") == title
    for n in range(5, 12):
        add_signal(db, f"c{n}", "B wording?")
    assert group(ctx, fake(), "m", "e").counts["groups_titled"] == 0
    assert rows(db, "SELECT id, question FROM question_groups") == title


@pytest.mark.parametrize(("match", "sizes"), [(1, [6]), (0, [3, 3])])
def test_new_group_joins_a_titled_one_that_asks_the_same(
    db: Db, ctx: RunContext, match: int, sizes: list[int]
) -> None:
    for n in range(3):
        add_signal(db, f"a{n}", "A wording?", age=n + 5)
    group(ctx, fake(), "m", "e")
    for n in range(3):
        add_signal(db, f"c{n}", "C wording?", age=n)
    # The judge keeps C apart when it arrives, then decides again once it has three mentions.
    verdicts = iter([0, match])
    gemini = fake(
        Decisions=lambda _: Decisions(decisions=[Decision(item=1, difference="", match=next(verdicts))])
    )
    group(ctx, gemini, "m", "e")
    found = rows(db, "SELECT count(*) AS n FROM signals GROUP BY group_id ORDER BY group_id")
    assert [r["n"] for r in found] == sizes


def test_changed_embedding_model_is_refused(db: Db, ctx: RunContext) -> None:
    add_signal(db, "c1", "A first question?")
    group(ctx, fake(), "m", "e")
    with pytest.raises(ValueError, match="Embedding model changed"):
        group(ctx, fake(), "m", "other")


@pytest.mark.parametrize(
    ("a", "b", "possible"),
    [
        ("Does Dove shampoo cause hair fall?", "Does Sebamed shampoo cause hair fall?", False),
        ("Is Man Matters serum good?", "Can a man use serum?", False),
        ("Does rosemary oil help?", "Does rosemary water help?", True),
        ("Does rosemary oil help?", "Does oil help?", False),
        ("Which shampoo is best?", "Which serum is best?", False),
        ("How can I stop hair fall?", "How can I stop hair fall after pregnancy?", False),
        ("What helps with dandruff and itching?", "How do I remove dandruff?", True),
        ("How can I stop hair fall?", "How can I reduce hair loss?", True),
    ],
)
def test_code_rules_out_different_subjects(a: str, b: str, possible: bool) -> None:
    finder = SpecificsFinder(["Dove", "Sebamed", "Man Matters", "rosemary oil", "hair", "Anti"])
    assert could_match(finder.find(a), finder.find(b)) is possible
