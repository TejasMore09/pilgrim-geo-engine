from __future__ import annotations

import csv
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import BaseModel

from geo.brands import every_brand, untracked_brands
from geo.config import load_brands, load_buyer_questions, load_hair_facts, load_products
from geo.db import Db
from geo.llm import Gemini, QuotaExhaustedError
from geo.pipeline.drafts import (
    DraftRules,
    Review,
    Writer,
    Written,
    checked_drafts,
    chosen_drafts,
    pick_facts,
    write_drafts,
)
from geo.pipeline.export import export
from geo.pipeline.opportunities import Rating, Ratings, find_opportunities, is_medical, page_question
from geo.pipeline.ranking import ranked_groups
from geo.pipeline.runs import RunContext, StepResult, start_run

NOW = datetime.now(UTC)
PRODUCTS = load_products().approved
SHAMPOO = next(p for p in PRODUCTS if p.id == "redensyl-shampoo")
OTHERS = [next(p for p in PRODUCTS if p.type == kind) for kind in ("oil", "serum")]
GOOD = f"Pick a mild one. [See it]({SHAMPOO.url}).\n\n|a|b|\n|---|---|\n|c|d|\n\n" + "clean soft hair " * 120
TOPICS = {
    "Which shampoo suits hair fall?": "shampoo",
    "How do I use hair oil?": "hair oil",
    "Which serum?": "serum",
}


class FakeGemini:
    def __init__(self, bodies: list[str] | None = None, quota: bool = False, page: str = "") -> None:
        self.bodies = bodies or []
        self.quota = quota
        self.page = page
        self.written = 0
        self.prompts: list[str] = []

    def generate_model(self, model: str, prompt: str, output: type[BaseModel], **_: Any) -> Any:
        if output is Ratings:
            formats: list[Any] = ["faq", "blog", "comparison"]
            return Ratings(
                ratings=[
                    Rating(
                        item=n + 1,
                        relevance=3,
                        suitable=True,
                        product_ids=[[SHAMPOO, *OTHERS][n % 3].id, "made-up"],
                        best_format=formats[n % 3],
                        reason="Fits.",
                        page_question=self.page,
                    )
                    for n in range(len(prompt.splitlines()))
                ]
            )
        if output is Review:
            return Review(answers_question=True, problems=[])
        if self.quota:
            raise QuotaExhaustedError("daily limit")
        self.written += 1
        self.prompts.append(prompt)
        link = re.findall(r"^Link: (\S+)", prompt, flags=re.MULTILINE)[0]
        body = self.bodies.pop(0) if self.bodies else GOOD.replace(SHAMPOO.url, link)
        return Written(title="A title", body_md=body)

    def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]


@pytest.fixture
def ctx(db: Db) -> RunContext:
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO videos (video_id, source, query) VALUES ('v', 'youtube', 'q'), ('w', 'youtube', 'q')"
        )
    return start_run(db, "cli")


def add_group(db: Db, question: str, ages: list[int], available: bool = True, videos: int = 2) -> int:
    with db.connection() as conn:
        row = conn.execute(
            "INSERT INTO question_groups (question, topic, anchor, embed_model) "
            "VALUES (%s, %s, '{1,0}', 'e') RETURNING id",
            (question, TOPICS.get(question, "other")),
        ).fetchone()
        assert row is not None
        for n, age in enumerate(ages):
            cid = f"g{row['id']}-{age}"
            conn.execute(
                "INSERT INTO comments (comment_id, source, video_id, url, body, published_at, available) "
                "VALUES (%s, 'youtube', %s, %s, 'x', %s, %s)",
                (cid, "vw"[n % videos], f"https://youtu.be/{cid}", NOW - timedelta(days=age), available),
            )
            conn.execute(
                "INSERT INTO signals (comment_id, position, kind, question, topic, group_id) "
                "VALUES (%s, 1, 'question', %s, 'other', %s)",
                (cid, question, row["id"]),
            )
    return int(row["id"])


def opportunities(ctx: RunContext, page: str = "") -> StepResult:
    gemini = cast(Gemini, FakeGemini(page=page))
    return find_opportunities(ctx, gemini, "m", "e", PRODUCTS, load_buyer_questions(), load_brands())


def draft(ctx: RunContext, gemini: FakeGemini) -> StepResult:
    detector = every_brand(load_brands())
    writer = Writer(cast(Gemini, gemini), "m", "r", load_hair_facts().facts, detector, "Pilgrim")
    return write_drafts(ctx, writer, PRODUCTS)


def test_recent_mentions_outrank_old_ones(db: Db, ctx: RunContext) -> None:
    old = add_group(db, "Old?", [700, 701, 702, 703])
    new = add_group(db, "New?", [1, 2, 3])
    add_group(db, "Deleted?", [1, 2, 3, 4], available=False)
    groups = ranked_groups(db)
    assert [g.id for g in groups] == [new, old]
    assert groups[0].example_urls[0].endswith("-1")


@pytest.mark.parametrize("question", ["How do I use minoxidil?", "Why is hair falling after pregnancy?"])
def test_medical_questions_are_recognised(question: str) -> None:
    assert is_medical(question)


def test_only_recurring_non_medical_questions_are_scored(db: Db, ctx: RunContext) -> None:
    add_group(db, "How do I apply minoxidil?", [1, 2, 3, 4, 5])
    add_group(db, "Which shampoo suits hair fall?", [1, 2, 3, 4, 5])
    add_group(db, "Asked by too few people?", [1, 2, 3, 4])
    add_group(db, "Asked under one video only?", [1, 2, 3, 4, 5, 6], videos=1)
    assert opportunities(ctx).counts == {"opportunities": 1, "suitable": 1}


def test_three_drafts_in_three_formats_and_a_rerun_writes_nothing_new(db: Db, ctx: RunContext) -> None:
    for question in TOPICS:
        add_group(db, question, [1, 2, 3, 4, 5])
    opportunities(ctx)
    gemini = FakeGemini()
    assert draft(ctx, gemini).counts["drafts_new"] == 3
    again = draft(ctx, gemini)
    assert (again.counts["drafts_new"], again.counts["drafts_kept"], gemini.written) == (0, 3, 3)
    with db.connection() as conn:
        formats = {r["format"] for r in conn.execute("SELECT format FROM drafts")}
    assert formats == {"faq", "blog", "comparison"}


PAGE = "What should you look for in a rosemary shampoo?"


def test_another_brands_product_becomes_a_brand_free_page(db: Db, ctx: RunContext) -> None:
    add_group(db, "Is Mamaearth rosemary shampoo effective?", [1, 2, 3, 4, 5])
    assert opportunities(ctx, page=PAGE).counts == {"opportunities": 1, "suitable": 1}
    gemini = FakeGemini()
    assert draft(ctx, gemini).counts["drafts_new"] == 1
    assert "name no brand except Pilgrim: " + PAGE in gemini.prompts[0]
    assert "Mamaearth" not in gemini.prompts[0]
    [chosen] = chosen_drafts(db)
    assert (chosen["question"], chosen["asked_question"], chosen["format"]) == (
        PAGE,
        "Is Mamaearth rosemary shampoo effective?",
        "comparison",
    )


@pytest.mark.parametrize("page", ["", "Is Mamaearth or Pilgrim shampoo better?", "Is Biotique shampoo good?"])
def test_another_brands_product_without_a_clean_page_is_skipped(db: Db, ctx: RunContext, page: str) -> None:
    add_group(db, "Is Mamaearth rosemary shampoo effective?", [1, 2, 3, 4, 5])
    assert opportunities(ctx, page=page).counts == {"opportunities": 1, "suitable": 0}
    with db.connection() as conn:
        row = conn.execute("SELECT reason, page_question FROM opportunities").fetchone()
    assert row is not None and row["page_question"] is None and "another brand" in row["reason"]


def test_a_page_question_is_only_for_questions_naming_another_brand() -> None:
    detector = every_brand(load_brands())
    assert page_question("Which shampoo suits hair fall?", PAGE, detector, "Pilgrim") is None
    assert page_question("Is Pilgrim rosemary shampoo good?", PAGE, detector, "Pilgrim") is None
    assert page_question("Does bblunt shampoo work?", PAGE, detector, "Pilgrim") == PAGE


def test_each_draft_uses_the_format_its_scoring_chose(db: Db, ctx: RunContext) -> None:
    for question in TOPICS:
        add_group(db, question, [1, 2, 3, 4, 5])
    opportunities(ctx)
    with db.connection() as conn:
        conn.execute("UPDATE opportunities SET best_format = 'blog'")
    assert draft(ctx, FakeGemini()).counts["drafts_new"] == 3
    assert {d["format"] for d in chosen_drafts(db)} == {"blog"}


def test_drafts_get_mostly_different_hair_facts() -> None:
    facts, used = load_hair_facts().facts, set[str]()
    picked = []
    for about, kind in (("How can I stop hair fall?", "serum"), ("Which shampoo should I use?", "shampoo")):
        chosen = pick_facts(facts, about, [p for p in PRODUCTS if p.type == kind][:1], used)
        used |= {f.id for f in chosen}
        picked.append({f.id for f in chosen})
    assert all(1 <= len(p) <= 4 for p in picked)
    assert len(picked[0] & picked[1]) <= 1


def test_one_kind_of_product_gets_one_draft(db: Db, ctx: RunContext) -> None:
    for question in TOPICS:
        add_group(db, question, [1, 2, 3, 4, 5])
    opportunities(ctx)
    with db.connection() as conn:
        conn.execute("UPDATE opportunities SET product_ids = %s", ([SHAMPOO.id],))
    assert draft(ctx, FakeGemini()).counts["drafts_new"] == 1


def test_bad_draft_is_rewritten_then_blocked(db: Db, ctx: RunContext) -> None:
    add_group(db, "Which shampoo suits hair fall?", [1, 2, 3, 4, 5])
    opportunities(ctx)
    bad = GOOD + " It regrows hair."
    gemini = FakeGemini([bad, bad, bad])
    result = draft(ctx, gemini)
    assert (gemini.written, result.counts["drafts_blocked"]) == (3, 1)


def test_rewrite_can_rescue_a_draft(db: Db, ctx: RunContext) -> None:
    add_group(db, "Which shampoo suits hair fall?", [1, 2, 3, 4, 5])
    opportunities(ctx)
    assert draft(ctx, FakeGemini([GOOD + " It cures hair fall.", GOOD])).counts["drafts_new"] == 1


def test_saved_draft_is_corrected_when_the_checks_get_stricter(db: Db, ctx: RunContext) -> None:
    add_group(db, "Which shampoo suits hair fall?", [1, 2, 3, 4, 5])
    opportunities(ctx)
    draft(ctx, FakeGemini())
    with db.connection() as conn:  # as if it was saved before this check existed
        conn.execute("UPDATE drafts SET body_md = body_md || ' Rosemary does not cause shedding.'")
    gemini = FakeGemini()
    assert draft(ctx, gemini).counts["drafts_new"] == 1
    assert draft(ctx, gemini).counts["drafts_kept"] == 1
    with db.connection() as conn:
        rows = conn.execute("SELECT status, body_md, checks FROM drafts").fetchall()
    assert (len(rows), gemini.written, rows[0]["status"]) == (1, 1, "ready")
    assert "does not cause" not in rows[0]["body_md"]
    assert "does not cause" in rows[0]["checks"]["problems_by_version"][0][0]


def test_quota_error_is_reported(db: Db, ctx: RunContext) -> None:
    add_group(db, "Which shampoo suits hair fall?", [1, 2, 3, 4, 5])
    opportunities(ctx)
    assert "Stopped with 0 drafts ready" in draft(ctx, FakeGemini(quota=True)).errors[0]


def rules() -> DraftRules:
    return DraftRules(PRODUCTS, load_hair_facts().facts, every_brand(load_brands()), "Pilgrim")


def test_a_draft_that_fails_todays_checks_is_held_back(db: Db, ctx: RunContext, tmp_path: Path) -> None:
    for question in TOPICS:
        add_group(db, question, [1, 2, 3, 4, 5])
    opportunities(ctx)
    draft(ctx, FakeGemini())
    with db.connection() as conn:  # as if written before the opening check existed
        conn.execute(
            "UPDATE drafts SET body_md = 'You cannot stop shedding. ' || body_md "
            "WHERE id = (SELECT min(id) FROM drafts)"
        )
    result = export(ctx, tmp_path, rules(), untracked_brands(load_brands()))
    assert (result.counts["drafts"], result.counts["drafts_held_back"]) == (2, 1)
    assert len(list((tmp_path / "content").glob("*.md"))) == 2
    held = [d for d in checked_drafts(db, rules()) if d["problems"]]
    assert len(held) == 1 and "negative framing" in held[0]["problems"][0]


def test_export_is_the_same_on_rerun(db: Db, ctx: RunContext, tmp_path: Path) -> None:
    for question in TOPICS:
        add_group(db, question, [1, 2, 3, 4, 5])
    add_group(db, "How do I apply minoxidil?", [1, 2, 3, 4, 5])
    opportunities(ctx)
    draft(ctx, FakeGemini())
    export(ctx, tmp_path, rules(), untracked_brands(load_brands()))
    first = {p.name: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    export(ctx, tmp_path, rules(), untracked_brands(load_brands()))
    assert {p.name: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == first
    assert len(list((tmp_path / "content").glob("*.md"))) == 3
    assert all(
        '<script type="application/ld+json">' in f.read_text(encoding="utf-8")
        for f in (tmp_path / "content").glob("*.md")
    )
    with db.connection() as conn:  # a draft no run has chosen stays out of the export and the dashboard
        conn.execute(
            "INSERT INTO drafts (group_id, format, inputs_hash, title, body_md, status, model) "
            "SELECT group_id, format, 'older', 'Not chosen', 'x', 'ready', 'm' FROM drafts LIMIT 1"
        )
    assert "Not chosen" not in {d["title"] for d in chosen_drafts(db)}
    with (tmp_path / "questions.csv").open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    assert list(rows[0]) == ["group_id", "question", "mentions", "latest_date", "example_urls"]
    assert rows[0]["group_id"].startswith("G-")
    assert "minoxidil" not in (tmp_path / "questions.csv").read_text(encoding="utf-8")
    assert "minoxidil" in (tmp_path / "questions_medical.csv").read_text(encoding="utf-8")
    header = (tmp_path / "share_of_voice.csv").read_text(encoding="utf-8").splitlines()[0]
    assert header == "run_date,model,brand,answers_mentioning,total_questions"
