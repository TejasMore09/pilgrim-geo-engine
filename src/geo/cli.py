"""Command line. Each command calls the same functions as the API and the weekly workflow."""

from __future__ import annotations

import typer

from geo import config
from geo.db import make_pool, migrate
from geo.settings import get_settings

app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_show_locals=False)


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
    typer.echo(f"brands: {len(brands.brands)}")
    typer.echo(f"buyer questions: {len(questions.questions)} (set {questions.fingerprint})")
    typer.echo(f"search queries: {len(queries.queries)}")
    typer.echo(f"products: {len(products.products)} listed, {len(products.approved)} approved for drafts")


if __name__ == "__main__":
    app()
