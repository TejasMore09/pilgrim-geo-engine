"""Connects the pipeline steps to the real services. The CLI, API and workflow all start here."""

from __future__ import annotations

import logging
from functools import partial

from geo import config
from geo.brands import BrandDetector, every_brand, untracked_brands
from geo.db import Db
from geo.llm import Gemini, Groq
from geo.pipeline import share_of_voice as sov
from geo.pipeline.collect import collect as collect_comments
from geo.pipeline.drafts import DraftRules, Writer, write_drafts
from geo.pipeline.export import export as export_files
from geo.pipeline.extract import extract as extract_signals
from geo.pipeline.group import group as group_signals
from geo.pipeline.opportunities import find_opportunities
from geo.pipeline.runs import RunContext, Step, StepResult, Trigger, record_usage, run_steps, start_run
from geo.settings import OUTPUT_DIR, Settings, get_settings
from geo.sources.youtube import YouTube

log = logging.getLogger(__name__)


def make_gemini(db: Db, settings: Settings) -> Gemini:
    return Gemini(settings.require("google_api_key"), on_usage=partial(record_usage, db))


def make_groq(db: Db, settings: Settings) -> Groq:
    return Groq(settings.require("groq_api_key"), on_usage=partial(record_usage, db))


def collect(ctx: RunContext) -> StepResult:
    key = get_settings().require("youtube_api_key")
    source = YouTube(key, on_usage=partial(record_usage, ctx.db))
    return collect_comments(ctx, source, config.load_queries())


def extract(ctx: RunContext) -> StepResult:
    settings = get_settings()
    return extract_signals(ctx, make_gemini(ctx.db, settings), settings.extract_model)


def group(ctx: RunContext) -> StepResult:
    settings = get_settings()
    gemini = make_gemini(ctx.db, settings)
    return group_signals(ctx, gemini, settings.extract_model, settings.embed_model)


def sov_series(db: Db, settings: Settings) -> list[sov.Series]:
    gemini, groq = make_gemini(db, settings), make_groq(db, settings)
    groq_name = settings.sov_groq_model.split("/")[-1]
    shared = {"system": sov.SYSTEM_PROMPT, "temperature": sov.TEMPERATURE}
    return [
        sov.Series(
            key="gemini",
            label=f"{settings.sov_gemini_model} (ungrounded)",
            grounded=False,
            repeats=sov.REPEATS,
            provider="gemini",
            ask=lambda q: gemini.generate(settings.sov_gemini_model, q, max_tokens=2048, **shared),  # type: ignore[arg-type]
        ),
        sov.Series(
            key="groq",
            label=f"{groq_name} (ungrounded)",
            grounded=False,
            repeats=sov.REPEATS,
            provider="groq",
            ask=lambda q: groq.chat(settings.sov_groq_model, q, **shared),  # type: ignore[arg-type]
        ),
        sov.Series(
            key="groq-search",
            label=f"{groq_name} + web search (grounded sample)",
            grounded=True,
            repeats=1,
            provider="groq",
            ask=lambda q: groq.chat(settings.sov_groq_model, q, search=True, **shared),  # type: ignore[arg-type]
        ),
    ]


def share_of_voice(
    ctx: RunContext, *, kind: sov.Kind = "trend", citations_for: int | None = None
) -> StepResult:
    """Measure today, or finish the citations sample of an earlier measurement."""
    settings, brands = get_settings(), config.load_brands()
    series = sov_series(ctx.db, settings)
    if citations_for is not None:
        series = [s for s in series if s.grounded]
    elif kind == "check":
        series = [s for s in series if not s.grounded]
    return sov.measure(
        ctx,
        config.load_buyer_questions(),
        BrandDetector(brands),
        brands.names,
        series,
        kind=kind,
        measurement_id=citations_for,
    )


def opportunities(ctx: RunContext) -> StepResult:
    settings = get_settings()
    return find_opportunities(
        ctx,
        make_gemini(ctx.db, settings),
        settings.extract_model,
        settings.embed_model,
        config.load_products().approved,
        config.load_buyer_questions(),
        config.load_brands(),
    )


def drafts(ctx: RunContext) -> StepResult:
    settings, brands = get_settings(), config.load_brands()
    # The drafting model allows 5 requests a minute, so this client is slower than the others.
    key, usage = settings.require("google_api_key"), partial(record_usage, ctx.db)
    writer = Writer(
        gemini=Gemini(key, on_usage=usage, min_interval=13),
        draft_model=settings.draft_model,
        review_model=settings.extract_model,
        facts=config.load_hair_facts().facts,
        detector=every_brand(brands),  # drafts name no other brand, tracked or not
        own_brand=brands.own_brand,
    )
    return write_drafts(ctx, writer, config.load_products().approved)


def draft_rules() -> DraftRules:
    """Today's code checks for saved drafts: the export and the API both hold back drafts that fail them."""
    brands = config.load_brands()
    products, facts = config.load_products().approved, config.load_hair_facts().facts
    return DraftRules(products, facts, every_brand(brands), brands.own_brand)


def export(ctx: RunContext) -> StepResult:
    return export_files(ctx, OUTPUT_DIR, draft_rules(), untracked_brands(config.load_brands()))


# Share of voice goes first: it has to finish on its date, so it gets the shared Gemini quota before anything else.
STEPS: dict[str, Step] = {
    "share_of_voice": share_of_voice,
    "collect": collect,
    "extract": extract,
    "group": group,
    "opportunities": opportunities,
    "drafts": drafts,
    "export": export,
}


def run_pipeline(
    db: Db, trigger: Trigger, only: list[str] | None = None, workflow_url: str | None = None
) -> tuple[int, str]:
    """Run all steps, or just the named ones, in pipeline order. Returns the run id and its status."""
    unknown = set(only or []) - set(STEPS)
    if unknown:
        raise ValueError(f"Unknown step: {', '.join(sorted(unknown))}. Steps: {', '.join(STEPS)}")
    ctx = start_run(db, trigger, workflow_url)
    status = run_steps(ctx, {name: step for name, step in STEPS.items() if not only or name in only})
    return ctx.run_id, status
