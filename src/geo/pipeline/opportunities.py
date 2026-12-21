"""Step 5: decide which questions Pilgrim should answer.

Score = 40% demand + 30% relevance + 30% AI gap.
- demand: recent mentions, on a log scale so one huge topic doesn't flatten the rest
- relevance: how well an approved Pilgrim product fits the question (judged by an LLM, 0 to 3)
- AI gap: how often AI answers to the closest buyer questions name a competitor but not Pilgrim
A question about another brand's product becomes a brand-free page about that product type or ingredient,
scored like any other. Only the top recurring questions are scored. Medical ones are left out: they are never turned into content.
"""

from __future__ import annotations

import logging
import math
from typing import Literal

import numpy as np
from pydantic import BaseModel

from geo.brands import BrandDetector, every_brand
from geo.checks import check_claims
from geo.config import BrandConfig, BuyerQuestions, Product
from geo.db import Db
from geo.llm import Gemini
from geo.pipeline.group import unit
from geo.pipeline.ranking import RankedGroup, content_groups, is_medical
from geo.pipeline.runs import RunContext, StepResult

log = logging.getLogger(__name__)

WEIGHTS = {"demand": 0.4, "relevance": 0.3, "ai_gap": 0.3}
MIN_MENTIONS = 5  # fewer people than this is too thin a reason to write a page
NEAREST = 3
HIDDEN_REASON = "Reason hidden: the AI's wording claimed more than a cosmetic may. The score is unchanged."

PROMPT = """You help the brand team at Pilgrim, an Indian cosmetics brand, choose questions to answer on its website.
For each numbered question give:
- relevance: 3 = one of the products below is a direct answer; 2 = a product is a useful part of the answer;
  1 = loosely related; 0 = not related.
- suitable: false if answering it well needs medical advice (medicines, conditions, regrowing hair, bald
  patches), if it's about a person in a video, or if it's too vague to answer. A question about another brand's
  product is suitable when a product below is of the same type or has the same key ingredient.
- page_question: only for a question that names a brand other than Pilgrim. The same need, asked about the product
  type or ingredient and naming no brand at all, e.g. "What should you look for in a rosemary shampoo?". Use
  best_format "comparison" for these. Empty for every other question.
- product_ids: up to 2 products that fit, best first. Empty if none.
- best_format: "faq" for quick practical questions, "blog" for questions that need explaining,
  "comparison" for choosing between ingredients or product types.
- reason: one plain sentence, at most 25 words, saying why this is or isn't worth answering.

Products:
"""


class Rating(BaseModel):
    item: int
    relevance: int
    suitable: bool
    product_ids: list[str]
    best_format: Literal["faq", "blog", "comparison"]
    reason: str
    page_question: str = ""


class Ratings(BaseModel):
    ratings: list[Rating]


def find_opportunities(
    ctx: RunContext,
    gemini: Gemini,
    model: str,
    embed_model: str,
    products: list[Product],
    buyer_questions: BuyerQuestions,
    brands: BrandConfig,
) -> StepResult:
    groups = [g for g in content_groups(ctx.db) if g.mentions >= MIN_MENTIONS]
    if not groups:
        return StepResult(counts={"opportunities": 0}, skipped=True)

    ratings = _rate(gemini, model, groups, products)
    detector = every_brand(brands)
    pages = {
        g.id: page_question(g.question, ratings[g.id].page_question, detector, brands.own_brand)
        for g in groups
        if g.id in ratings
    }
    texts = {g.id: pages.get(g.id) or g.question for g in groups}
    gaps = _ai_gaps(ctx.db, gemini, embed_model, groups, texts, buyer_questions, brands.own_brand)
    known = {p.id for p in products}
    top = max(g.weight for g in groups)
    suitable_count = 0
    with ctx.db.connection() as conn, conn.transaction():
        conn.execute("DELETE FROM opportunities WHERE run_id = %s", (ctx.run_id,))
        for g in groups:
            rating = ratings.get(g.id)
            if rating is None:
                continue
            demand = math.log1p(g.weight) / math.log1p(top)
            relevance = min(max(rating.relevance, 0), 3) / 3
            score = (
                WEIGHTS["demand"] * demand
                + WEIGHTS["relevance"] * relevance
                + WEIGHTS["ai_gap"] * gaps.get(g.id, 0.0)
            )
            product_ids = [p for p in rating.product_ids if p in known][:2]
            page = pages[g.id]
            names_brand = _names_other_brand(g.question, detector, brands.own_brand)
            suitable = (
                rating.suitable
                and bool(product_ids)
                and relevance > 0.5
                and not is_medical(g.question)
                and (page is not None or not names_brand)
            )
            suitable_count += suitable
            reason = checked_reason(rating.reason[:300], g.question, products)
            if names_brand and page is None:
                reason = "Names another brand, and no brand-free page question was found."
            conn.execute(
                "INSERT INTO opportunities (run_id, group_id, demand, relevance, ai_gap, score, suitable, "
                "reason, product_ids, best_format, page_question) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    ctx.run_id,
                    g.id,
                    demand,
                    relevance,
                    gaps.get(g.id, 0.0),
                    score,
                    suitable,
                    reason,
                    product_ids,
                    "comparison" if page else rating.best_format,
                    page,
                ),
            )
    return StepResult(
        counts={"opportunities": len(ratings), "suitable": suitable_count},
        errors=[] if gaps else ["No share of voice yet, so the AI gap is counted as 0"],
    )


def page_question(question: str, suggested: str, detector: BrandDetector, own_brand: str) -> str | None:
    """For a question that names another brand: the brand-free question the page answers. None if unusable."""
    suggested = " ".join(suggested.split())
    if not _names_other_brand(question, detector, own_brand) or len(suggested) < 10:
        return None
    if detector.find(suggested):  # not even our own name: the page is about the product type
        return None
    return suggested


def _names_other_brand(text: str, detector: BrandDetector, own_brand: str) -> bool:
    return any(m.brand != own_brand for m in detector.find(text))


def checked_reason(reason: str, question: str, products: list[Product]) -> str:
    """The rating model's reason is shown to the brand team, so it gets the same claim check as a draft."""
    names = [n for p in products for n in (p.name, p.short_name)]
    return HIDDEN_REASON if check_claims(reason, [*names, question]) else reason


def _rate(
    gemini: Gemini, model: str, groups: list[RankedGroup], products: list[Product]
) -> dict[int, Rating]:
    catalogue = "\n".join(
        f"- {p.id}: {p.short_name} ({p.type}); topics: {', '.join(p.topics)}" for p in products
    )
    prompt = "\n".join(f"{n}. {g.question}" for n, g in enumerate(groups, start=1))
    reply = gemini.generate_model(model, prompt, Ratings, system=PROMPT + catalogue)
    return {groups[r.item - 1].id: r for r in reply.ratings if 1 <= r.item <= len(groups)}


def _ai_gaps(
    db: Db,
    gemini: Gemini,
    embed_model: str,
    groups: list[RankedGroup],
    texts: dict[int, str],
    buyer_questions: BuyerQuestions,
    own_brand: str,
) -> dict[int, float]:
    """Share of answers to the closest buyer questions that name a competitor but not our brand."""
    with db.connection() as conn:
        rows = conn.execute(
            """
            WITH latest AS (SELECT id FROM sov_measurements WHERE kind = 'trend' AND status = 'complete'
                            ORDER BY run_date DESC LIMIT 1),
            answers AS (
                SELECT a.id, a.question_id,
                       coalesce(bool_or(m.brand = %(own)s), false) AS own,
                       coalesce(bool_or(m.brand <> %(own)s), false) AS competitor
                FROM sov_answers a LEFT JOIN sov_mentions m ON m.answer_id = a.id
                WHERE a.measurement_id = (SELECT id FROM latest) AND NOT a.grounded
                GROUP BY a.id)
            SELECT question_id, avg((competitor AND NOT own)::int)::float AS gap FROM answers GROUP BY question_id
            """,
            {"own": own_brand},
        ).fetchall()
    gap = {r["question_id"]: r["gap"] for r in rows}
    asked = [q for q in buyer_questions.questions if q.id in gap]
    if not asked:
        return {}
    vectors = unit(gemini.embed(embed_model, [q.text for q in asked] + [texts[g.id] for g in groups]))
    similarity = vectors[len(asked) :] @ vectors[: len(asked)].T
    values = np.array([gap[q.id] for q in asked])
    return {
        g.id: float(values[np.argsort(-similarity[i], kind="stable")[:NEAREST]].mean())
        for i, g in enumerate(groups)
    }
