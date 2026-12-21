"""Step 6: write a draft for the three best opportunities: one FAQ, one blog section, one comparison.

The writer gets only approved product facts and sourced hair facts. Each draft is checked by code and by
a second model, and rewritten up to twice with the problems listed. If it still fails it's saved as
'blocked' for a person to look at, and never exported.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, replace
from typing import Any, Literal

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ValidationError

from geo.brands import BrandDetector
from geo.checks import (
    Problem,
    check_breakage,
    check_claims,
    check_competitors,
    check_flat_denials,
    check_links,
    check_numbers,
    check_properties,
    check_vague_shares,
)
from geo.config import HairFact, Product
from geo.db import Db
from geo.llm import ApiError, Gemini, QuotaExhaustedError
from geo.pipeline.ranking import group_label
from geo.pipeline.runs import RunContext, StepResult

log = logging.getLogger(__name__)

Format = Literal["faq", "blog", "comparison"]
FORMATS: tuple[Format, ...] = ("faq", "blog", "comparison")
WANTED = 3
MAX_REWRITES = 2
MAX_CANDIDATES = 6
PROMPT_VERSION = "3"
WORDS = {"faq": (250, 700), "blog": (350, 900), "comparison": (300, 800)}

SYSTEM_PROMPT = """You write website content for Pilgrim, an Indian skincare and haircare brand.
The reader is a shopper in India with a real question. Answer it honestly, the way a knowledgeable friend would.

Style
- Answer the question directly in the first two sentences, so a reader or an AI assistant can quote them alone.
- Plain, warm English. Short sentences. No hype, no filler, no em dashes, no exclamation marks.
- Be useful first. Mention a Pilgrim product only where it fits, as one option, with a link the first time.
- Say what a product can't do, when that helps the reader decide.

Facts
- About products: use only the product facts given. Don't add benefits, ingredients, prices or results.
- About hair: use the sourced hair facts given. Link each source page once, the first time you use it, as a
  natural part of the sentence. After that, state the advice plainly: never repeat "according to" line by line.
  Beyond those facts, give only ordinary hair-care advice (washing, conditioning, combing, patch testing, reading labels). Never invent
  studies, statistics or expert opinions.
- When evidence is small or early, say it isn't proven. Don't claim it works, and don't claim it doesn't.
- Use no numbers except the ones in the facts.
- Use only the links given.

Cosmetic rules, which are strict
- Never say or hint that a product, ingredient or routine cures, heals, treats, regrows hair, grows hair,
  stops, reduces or controls hair fall, or works on roots, follicles, blood flow or hormones.
- You may say products clean, condition, soften, detangle, add shine, suit a scalp type, and help reduce
  breakage if the product facts say so.
- Don't name medicines or medical conditions. Don't promise when results will appear.
- Don't say best, proven, guaranteed or recommended by doctors.
- Don't name any other brand.
- For sudden, patchy or worrying hair fall, tell the reader to see a doctor.

Markdown only in `body_md`. Start with the direct answer, not a title. Use ## and ### headings."""

SHAPES: dict[Format, str] = {
    "faq": "Write an FAQ. First the direct answer to the main question. Then 4 to 6 follow-up questions as ### "
    "headings, each answered in 2 to 4 sentences. Base the follow-ups on the related questions where they fit.",
    "blog": "Write a blog section of 450 to 650 words with 3 or 4 ## headings. First the direct answer, then explain, "
    "then practical steps the reader can follow this week.",
    "comparison": "Write a comparison. First the direct answer, then a markdown table comparing the 2 to 4 options in "
    "the question (product types or ingredients, never brands), then ## 'Which one suits you' with short advice for "
    "different people.",
}

REVIEW_PROMPT = """You check website content for a cosmetics brand before it is published. Be strict but fair.
Report a problem only if you can quote the exact words from the draft.
- answers_question: does the opening answer the main question directly?
- problems: list quotes that (a) claim or clearly imply that a product or ingredient treats, cures, regrows hair
  or reduces hair fall, or (b) state a product fact that isn't in the product facts, or (c) state a scientific or
  medical fact that isn't in the hair facts, or goes further than them in either direction.
Ordinary hair-care advice, honest limits ("this can't promise less hair fall") and advice to see a doctor are fine."""


class Written(BaseModel):
    title: str
    body_md: str


class ReviewProblem(BaseModel):
    quote: str
    why: str


class Review(BaseModel):
    answers_question: bool
    problems: list[ReviewProblem]


@dataclass(frozen=True)
class Brief:
    group_id: int
    question: str
    topic: str
    format: Format
    products: list[Product]
    related: list[str]
    brand_free: bool = False  # people asked about another brand's product; the page covers the product type


@dataclass(frozen=True)
class Writer:
    gemini: Gemini
    draft_model: str
    review_model: str
    facts: list[HairFact]
    detector: BrandDetector
    own_brand: str


def write_drafts(ctx: RunContext, writer: Writer, products: list[Product]) -> StepResult:
    result = StepResult(counts={"drafts_new": 0, "drafts_kept": 0, "drafts_blocked": 0})
    open_formats = list(FORMATS)
    types: set[str] = set()
    ready = tried = 0
    for row in _opportunities(ctx.db):
        if ready == WANTED or tried == MAX_CANDIDATES:
            break
        chosen = [p for p in products if p.id in row["product_ids"]]
        lead = next(p.type for p in chosen if p.id == row["product_ids"][0])
        if lead in types:  # three drafts about three different kinds of product
            continue
        saved = _ready_format(ctx.db, row["group_id"])
        wanted: Format = saved or row["best_format"]
        if wanted not in open_formats:
            if saved:
                continue
            wanted = open_formats[0]
        tried += 1
        related = _related(ctx.db, row["group_id"], row["topic"])
        brief = Brief(
            row["group_id"], row["question"], row["topic"], wanted, chosen, related, row["brand_free"]
        )
        name = f"{group_label(brief.group_id)} {brief.format}"
        try:
            status = _draft(ctx, writer, brief, products)
        except QuotaExhaustedError as exc:
            result.errors.append(f"Stopped with {ready} drafts ready: {exc}")
            break
        except (ApiError, ValidationError) as exc:
            result.errors.append(f"{name}: {type(exc).__name__}: {str(exc)[:200]}")
            continue
        key = {"new": "drafts_new", "kept": "drafts_kept", "blocked": "drafts_blocked"}[status]
        result.counts[key] = int(result.counts[key]) + 1
        ctx.beat()
        if status == "blocked":
            result.errors.append(f"{name}: blocked by the checks")
            continue
        ready += 1
        types.add(lead)
        open_formats.remove(brief.format)
    return result


def chosen_drafts(db: Db) -> list[dict[str, Any]]:
    """The current draft of each format. The export and the dashboard both show these."""
    with db.connection() as conn:
        return conn.execute(
            "SELECT DISTINCT ON (d.format) d.*, coalesce(d.question, g.question) AS question, "
            "g.question AS asked_question FROM drafts d JOIN question_groups g ON g.id = d.group_id "
            "WHERE d.status = 'ready' AND d.chosen_run_id IS NOT NULL "
            "ORDER BY d.format, d.chosen_run_id DESC, d.id DESC"
        ).fetchall()


def _opportunities(db: Db) -> list[dict[str, Any]]:
    with db.connection() as conn:
        return conn.execute(
            "SELECT o.group_id, coalesce(o.page_question, g.question) AS question, "
            "o.page_question IS NOT NULL AS brand_free, g.topic, o.best_format, o.product_ids "
            "FROM opportunities o JOIN question_groups g ON g.id = o.group_id "
            "WHERE o.suitable AND o.run_id = (SELECT max(run_id) FROM opportunities) ORDER BY o.score DESC, o.group_id"
        ).fetchall()


def _ready_format(db: Db, group_id: int) -> Format | None:
    with db.connection() as conn:
        row = conn.execute(
            "SELECT format FROM drafts WHERE group_id = %s AND status = 'ready' ORDER BY created_at DESC LIMIT 1",
            (group_id,),
        ).fetchone()
    return row["format"] if row else None


def _related(db: Db, group_id: int, topic: str) -> list[str]:
    """Other real questions on the same topic, most asked first."""
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT g.question FROM question_groups g JOIN signals s ON s.group_id = g.id "
            "WHERE g.topic = %s AND g.id <> %s GROUP BY g.id ORDER BY count(*) DESC, g.id LIMIT 8",
            (topic, group_id),
        ).fetchall()
    return [r["question"] for r in rows]


def _inputs_hash(brief: Brief, writer: Writer, products: list[Product]) -> str:
    """A draft is rewritten only when the instructions, the product list or the hair facts change.

    All products count, not the ones picked for this brief: the model picks a little differently each week,
    and that alone is no reason to replace a page a person may already have reviewed.
    """
    parts = [PROMPT_VERSION, brief.question, brief.format]
    parts += [f"{p.name}|{p.url}|{'|'.join(p.facts)}" for p in products]
    parts += [f"{f.text}|{f.url}" for f in writer.facts]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]


def _draft(
    ctx: RunContext, writer: Writer, brief: Brief, products: list[Product]
) -> Literal["new", "kept", "blocked"]:
    inputs_hash = _inputs_hash(brief, writer, products)
    with ctx.db.connection() as conn:
        row = conn.execute(
            "SELECT id, status, title, body_md FROM drafts WHERE group_id = %s AND format = %s AND inputs_hash = %s",
            (brief.group_id, brief.format, inputs_hash),
        ).fetchone()
    if row and row["status"] == "blocked":
        return "blocked"
    start: tuple[Written, list[Problem]] | None = None
    if row:
        # The checks get stricter over time, so a saved draft has to pass today's. They cost no model calls.
        saved = Written(title=row["title"], body_md=row["body_md"])
        linked = replace(brief, products=[p for p in products if p.url in saved.body_md])
        if problems := code_checks(writer, linked, saved):
            start, brief = (saved, problems), linked
        else:
            with ctx.db.connection() as conn:
                conn.execute("UPDATE drafts SET chosen_run_id = %s WHERE id = %s", (ctx.run_id, row["id"]))
            return "kept"

    written, history = _write(writer, brief, start)
    status = "blocked" if history[-1] else "ready"
    with ctx.db.connection() as conn:
        conn.execute(
            "INSERT INTO drafts (group_id, format, inputs_hash, title, body_md, status, checks, model, run_id, "
            "chosen_run_id, question) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (group_id, format, inputs_hash) DO UPDATE "
            "SET title = excluded.title, body_md = excluded.body_md, status = excluded.status, "
            "checks = excluded.checks, model = excluded.model, run_id = excluded.run_id, "
            "chosen_run_id = excluded.chosen_run_id, created_at = now()",
            (
                brief.group_id,
                brief.format,
                inputs_hash,
                written.title,
                written.body_md,
                status,
                Jsonb({"versions": len(history), "problems_by_version": history}),
                writer.draft_model,
                ctx.run_id,
                ctx.run_id if status == "ready" else None,
                brief.question,
            ),
        )
    log.info(
        "draft %s %s: %s after %d versions", group_label(brief.group_id), brief.format, status, len(history)
    )
    return "blocked" if status == "blocked" else "new"


def _write(
    writer: Writer, brief: Brief, start: tuple[Written, list[Problem]] | None = None
) -> tuple[Written, list[list[str]]]:
    """The last version, and the problems found in each version (none in the last one if it passed).

    With `start`, it corrects that version instead of writing a new one.
    """
    prompt = build_prompt(brief, writer.facts)
    request = prompt
    history: list[list[str]] = []
    if start:
        written, found = start
        history.append([str(p) for p in found])
        request = _fix_request(prompt, written, history[-1])
    while True:
        written = writer.gemini.generate_model(
            writer.draft_model, request, Written, system=SYSTEM_PROMPT, temperature=0.6
        )
        history.append([str(p) for p in review(writer, brief, written)])
        if not history[-1] or len(history) > MAX_REWRITES:
            return written, history
        request = _fix_request(prompt, written, history[-1])


def _fix_request(prompt: str, written: Written, problems: list[str]) -> str:
    listed = "\n".join(f"- {p}" for p in problems)
    return (
        f"{prompt}\n\nYour last version:\n{written.title}\n\n{written.body_md}\n\n"
        f"Fix only these problems and keep the rest:\n{listed}"
    )


def build_prompt(brief: Brief, facts: list[HairFact]) -> str:
    products = "\n\n".join(
        f"{p.short_name} ({p.type})\nFull name: {p.name}\nLink: {p.url}\n"
        + "\n".join(f"- {fact}" for fact in p.facts)
        for p in brief.products
    )
    hair = "\n".join(f"- {f.text} [{f.source}]({f.url})" for f in facts)
    related = "\n".join(f"- {q}" for q in brief.related) or "- none"
    asked = (
        "Main question. People asked it about another brand's product, so answer it for the product type or "
        "ingredient, and name no brand except Pilgrim"
        if brief.brand_free
        else "Main question, asked by real people"
    )
    return (
        f"{asked}: {brief.question}\n\n{SHAPES[brief.format]}\n\n"
        f"Product facts\n{products}\n\nSourced hair facts (use only the ones that help)\n{hair}\n\n"
        f"Related questions people asked\n{related}"
    )


def code_checks(writer: Writer, brief: Brief, written: Written) -> list[Problem]:
    text = f"{written.title}\n\n{written.body_md}"
    names = [n for p in brief.products for n in (p.name, p.short_name)]
    product_facts = [f for p in brief.products for f in [p.name, *p.facts]]
    hair_facts = [f"{f.text} {f.source}" for f in writer.facts]
    links = {p.url for p in brief.products} | {f.url for f in writer.facts}

    problems = check_claims(text, [*names, brief.question])
    problems += check_numbers(text, product_facts + hair_facts)
    problems += check_properties(text, product_facts)
    problems += check_breakage(text, product_facts)
    problems += check_flat_denials(text)
    problems += check_vague_shares(text)
    problems += check_links(text, links)
    problems += check_competitors(text, writer.detector, writer.own_brand)
    low, high = WORDS[brief.format]
    words = len(written.body_md.split())
    if not low <= words <= high:
        problems.append(Problem("length", f"{words} words", f"Keep it between {low} and {high} words."))
    if not any(p.url in text for p in brief.products):
        problems.append(Problem("no product link", "none", "Mention one fitting product with its link."))
    if brief.format == "comparison" and "|---" not in text.replace(" ", "").replace(":", ""):
        problems.append(Problem("no table", "none", "Add the comparison table."))
    return problems


def review(writer: Writer, brief: Brief, written: Written) -> list[Problem]:
    """Code checks first. The second model only reads drafts that pass them."""
    if problems := code_checks(writer, brief, written):
        return problems
    text = f"{written.title}\n\n{written.body_md}"
    prompt = f"{build_prompt(brief, writer.facts)}\n\nDRAFT TO CHECK\n{text}"
    verdict = writer.gemini.generate_model(writer.review_model, prompt, Review, system=REVIEW_PROMPT)
    if not verdict.answers_question:
        problems.append(Problem("opening", text[:80], "Answer the main question in the first two sentences."))
    # A quote that isn't in the draft is the reviewer's mistake, not the writer's.
    problems += [Problem("reviewer", p.quote, p.why) for p in verdict.problems if p.quote and p.quote in text]
    return problems
