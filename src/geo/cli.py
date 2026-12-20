"""Command line. Each command calls the same functions as the API and the weekly workflow."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

import typer

from geo import config
from geo.brands import BrandDetector
from geo.db import Db, make_pool, migrate
from geo.pipeline import share_of_voice as sov
from geo.pipeline import steps
from geo.pipeline.runs import Trigger, run_steps, start_run
from geo.settings import get_settings

app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_show_locals=False)


@app.callback()
def main() -> None:
    """Pilgrim GEO engine."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)


@contextmanager
def database() -> Iterator[Db]:
    with make_pool(get_settings().require("database_url")) as db:
        migrate(db)
        yield db


@app.command("migrate")
def migrate_command() -> None:
    """Create or update the database tables."""
    with make_pool(get_settings().require("database_url")) as db:
        applied = migrate(db)
    typer.echo(f"Applied: {', '.join(applied)}" if applied else "Database is up to date.")


@app.command("check-config")
def check_config() -> None:
    """Validate the files in config/ without calling any service."""
    brands = config.load_brands()
    questions = config.load_buyer_questions()
    queries = config.load_queries()
    products = config.load_products()
    facts = config.load_hair_facts()
    typer.echo(f"brands: {len(brands.brands)}")
    typer.echo(f"buyer questions: {len(questions.questions)} (set {questions.fingerprint})")
    typer.echo(f"search queries: {len(queries.queries)}")
    typer.echo(f"products: {len(products.products)} listed, {len(products.approved)} approved for drafts")
    typer.echo(f"hair facts: {len(facts.facts)}")


@app.command()
def run(
    only: Annotated[list[str] | None, typer.Option(help="Run just this step. Repeat for several.")] = None,
    trigger: Annotated[str, typer.Option(help="schedule, manual, api or cli")] = "cli",
    workflow_url: Annotated[str | None, typer.Option(help="Link to the workflow run, if any")] = None,
) -> None:
    """Run the pipeline. Safe to repeat: finished work is skipped and interrupted work continues."""
    kinds: dict[str, Trigger] = {"schedule": "schedule", "manual": "manual", "api": "api", "cli": "cli"}
    if trigger not in kinds:
        raise typer.BadParameter(f"trigger must be one of {', '.join(kinds)}")
    with database() as db:
        run_id, status = steps.run_pipeline(db, kinds[trigger], only, workflow_url)
    typer.echo(f"Run {run_id}: {status}")
    if status == "failed":
        raise typer.Exit(1)


@app.command("sov-check")
def sov_check() -> None:
    """Repeat the ungrounded measurement now, outside the trend, to test how stable it is."""
    with database() as db:
        ctx = start_run(db, "cli")
        status = run_steps(ctx, {"share_of_voice_check": lambda c: steps.share_of_voice(c, kind="check")})
    typer.echo(f"Run {ctx.run_id}: {status}")


@app.command("sov-citations")
def sov_citations(measurement_id: int) -> None:
    """Finish the web-search citations sample of an earlier measurement."""
    with database() as db:
        ctx = start_run(db, "cli")
        status = run_steps(
            ctx, {"share_of_voice_citations": lambda c: steps.share_of_voice(c, citations_for=measurement_id)}
        )
    typer.echo(f"Run {ctx.run_id}: {status}")


@app.command("sov-rescan")
def sov_rescan() -> None:
    """Re-detect brands in stored answers after changing config/brands.yaml. Makes no model calls."""
    brands = config.load_brands()
    with database() as db:
        changed = sov.rescan(db, BrandDetector(brands), brands.names)
    typer.echo(f"{changed} answers changed")


if __name__ == "__main__":
    app()
