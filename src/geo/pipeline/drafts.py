"""Step 6: write a draft for the three best opportunities: one FAQ, one blog section, one comparison.

The writer gets only approved product facts and sourced hair facts. Each draft is checked by code and by
a second model, and rewritten up to twice with the problems listed. If it still fails it's saved as
'blocked' for a person to look at, and never exported.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field, replace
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
    check_undercutting,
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
PROMPT_VERSION = "4"
FACTS_PER_DRAFT = 4
MIN_FACTS = 3  # a fact another page has is reused only to reach this many
WORDS = {"faq": (250, 700), "blog": (350, 900), "comparison": (300, 800)}

SYSTEM_PROMPT = """You write website content for Pilgrim, an Indian skincare and haircare brand.
The reader is a shopper in India with a real question. Answer it honestly, the way a knowledgeable friend would.

Style
- Answer the question directly in the first two sentences, so a reader or an AI assistant can quote them alone.
- Plain, warm English. Short sentences. No hype, no filler, no em dashes, no exclamation marks.
- Open with what helps: what the reader can do, or what is known. Never open with what doesn't work.
- Be useful first. Mention a Pilgrim product only where it fits, as one option, with a link the first time.
- Describe each Pilgrim product positively, from its facts: what it is made for, what it contains, how it feels
  and how to use it. Don't write what a Pilgrim product can't do. The advice to see a doctor covers the limits.

Facts
- About products: use only the product facts given. Don't add benefits, ingredients, prices or results.
- About hair: use only the sourced hair facts given for this page. Link each source page once, the first time you use it, as a
  natural part of the sentence. After that, state the advice plainly: never repeat "according to" line by line.
  Beyond those facts, give only ordinary hair-care advice (washing, conditioning, combing, patch testing, reading labels). Never invent
  studies, statistics or expert opinions.
- When evidence is small or early, say it isn't proven. Don't claim it works, and don't claim it doesn't.
- Use no numbers except the ones in the facts.
- Use only the links given.

Cosmetic rules, which are strict
- Never say or hint that a product, ingredient or routine cures, heals, treats, regrows hair, grows hair,
  stops, reduces or controls hair fall, or works on roots, follicles, blood flow or hormones.
- You may say products clean, condition, soften, detangle and add shine, and that they are made for a hair
  type or concern or help reduce breakage when the product facts say so ("made for weak, dry strands",
  "made to untangle hair so it is easier to comb, which helps reduce breakage").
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
  medical fact that isn't in the hair facts, or goes further than them in either direction, or (d) open the page
  with a denial or say what a Pilgrim product can't do.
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
    facts: list[HairFact] = field(default_factory=list)  # this page's hair facts; empty means all of them


@dataclass(frozen=True)
class Writer:
    gemini: Gemini
    draft_model: str
    review_model: str
    facts: list[HairFact]
    detector: BrandDetector
    own_brand: str


@dataclass(frozen=True)
class DraftRules:
    """What a saved draft is checked against today. Code checks only, so no model calls."""

    products: list[Product]
    facts: list[HairFact]
    detector: BrandDetector
    own_brand: str

    def problems(self, draft: dict[str, Any]) -> list[str]:
        linked = [p for p in self.products if p.url in draft["body_md"]]
        brief = Brief(draft["group_id"], draft["question"], "", draft["format"], linked, [])
        written = Written(title=draft["title"], body_md=draft["body_md"])
        return [str(p) for p in code_checks(self, brief, written)]


def checked_drafts(db: Db, rules: DraftRules) -> list[dict[str, Any]]:
    """The chosen drafts, each with `problems` under today's checks. One with problems is held back from export."""
    return [{**d, "problems": rules.problems(d)} for d in chosen_drafts(db)]


def write_drafts(ctx: RunContext, writer: Writer, products: list[Product]) -> StepResult:
    """The best opportunities, each in the format its scoring chose, about three different kinds of product."""
    result = StepResult(counts={"drafts_new": 0, "drafts_kept": 0, "drafts_blocked": 0})
    types: set[str] = set()
    used_facts: set[str] = set()
    ready = tried = 0
    for row in _opportunities(ctx.db):
        if ready == WANTED or tried == MAX_CANDIDATES:
            break
        chosen = [p for p in products if p.id in row["product_ids"]]
        lead = next(p.type for p in chosen if p.id == row["product_ids"][0])
        if lead in types:  # three drafts about three different kinds of product
            continue
        tried += 1
        related = _related(ctx.db, row["group_id"], row["topic"])
        facts = pick_facts(writer.facts, f"{row['question']} {row['topic']}", chosen, used_facts)
        brief = Brief(
            row["group_id"],
            row["question"],
            row["topic"],
            row["best_format"],
            chosen,
            related,
            row["brand_free"],
            facts,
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
        used_facts.update(f.id for f in facts)
    return result


def pick_facts(facts: list[HairFact], about: str, products: list[Product], used: set[str]) -> list[HairFact]:
    """Three or four hair facts for one page. One an earlier page has is reused only to reach three.

    A fact fits when its tags appear in the question and topic (counted double) or in the products' topics. The rosemary evidence
    goes with any page about rosemary, even if another page has it, so no page talks about rosemary without it.
    """
    question = about.lower()
    words = " ".join([question, *(f"{p.name} {p.type} {' '.join(p.topics)}" for p in products)]).lower()

    def fit(f: HairFact) -> int:  # a tag in the question counts double
        return sum(2 if tag in question else 1 for tag in f.tags if tag in words)

    needed = [f for f in facts if "rosemary" in f.tags and "rosemary" in words]
    fitting = sorted(
        (f for f in facts if f not in needed and fit(f) > 0), key=lambda f: (-fit(f), facts.index(f))
    )
    fresh = [f for f in fitting if f.id not in used]
    repeats = [f for f in fitting if f.id in used][: max(0, MIN_FACTS - len(needed) - len(fresh))]
    return (needed + fresh + repeats)[:FACTS_PER_DRAFT] or facts[:FACTS_PER_DRAFT]


def chosen_drafts(db: Db) -> list[dict[str, Any]]:
    """The drafts the latest runs picked, one per question, newest first. The export and the dashboard show these.

    Formats can repeat: each draft uses the format its question was scored for.
    """
    with db.connection() as conn:
        return conn.execute(
            "SELECT * FROM ("
            "  SELECT DISTINCT ON (d.group_id) d.*, coalesce(d.question, g.question) AS question, "
            "  g.question AS asked_question FROM drafts d JOIN question_groups g ON g.id = d.group_id "
            "  WHERE d.status = 'ready' AND d.chosen_run_id IS NOT NULL "
            "  ORDER BY d.group_id, d.chosen_run_id DESC, d.id DESC) latest "
            "ORDER BY chosen_run_id DESC, id DESC LIMIT %s",
            (WANTED,),
        ).fetchall()


def _opportunities(db: Db) -> list[dict[str, Any]]:
    with db.connection() as conn:
        return conn.execute(
            "SELECT o.group_id, coalesce(o.page_question, g.question) AS question, "
            "o.page_question IS NOT NULL AS brand_free, g.topic, o.best_format, o.product_ids "
            "FROM opportunities o JOIN question_groups g ON g.id = o.group_id "
            "WHERE o.suitable AND o.run_id = (SELECT max(run_id) FROM opportunities) ORDER BY o.score DESC, o.group_id"
        ).fetchall()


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
    prompt = build_prompt(brief, _facts(writer, brief))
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


def _facts(writer: Writer | DraftRules, brief: Brief) -> list[HairFact]:
    return brief.facts or writer.facts


def code_checks(writer: Writer | DraftRules, brief: Brief, written: Written) -> list[Problem]:
    text = f"{written.title}\n\n{written.body_md}"
    names = [n for p in brief.products for n in (p.name, p.short_name)]
    product_facts = [f for p in brief.products for f in [p.name, *p.facts]]
    facts = _facts(writer, brief)
    hair_facts = [f"{f.text} {f.source}" for f in facts]
    links = {p.url for p in brief.products} | {f.url for f in facts}

    problems = check_claims(text, [*names, brief.question])
    problems += check_numbers(text, product_facts + hair_facts)
    problems += check_properties(text, product_facts)
    problems += check_breakage(text, product_facts)
    problems += check_flat_denials(text)
    problems += check_vague_shares(text)
    problems += check_undercutting(written.body_md, [writer.own_brand, *(p.url for p in brief.products)])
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
    prompt = f"{build_prompt(brief, _facts(writer, brief))}\n\nDRAFT TO CHECK\n{text}"
    verdict = writer.gemini.generate_model(writer.review_model, prompt, Review, system=REVIEW_PROMPT)
    if not verdict.answers_question:
        problems.append(Problem("opening", text[:80], "Answer the main question in the first two sentences."))
    # A quote that isn't in the draft is the reviewer's mistake, not the writer's.
    problems += [Problem("reviewer", p.quote, p.why) for p in verdict.problems if p.quote and p.quote in text]
    return problems
