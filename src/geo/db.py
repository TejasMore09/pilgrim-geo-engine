"""Postgres access: one connection pool and the SQL migrations.

Connection strings are never logged. Prepared statements are off, so Neon's pooled (PgBouncer)
URL works the same as the direct one.
"""

from __future__ import annotations

from importlib import resources

from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

Db = ConnectionPool[Connection[DictRow]]

# Any constant works; it only has to be the same for every process that migrates.
_MIGRATION_LOCK = 7_305_001


def make_pool(database_url: str, max_size: int = 4) -> Db:
    """An open pool. Autocommit: single statements commit at once, `conn.transaction()` groups several."""
    return ConnectionPool(
        conninfo=database_url,
        connection_class=Connection[DictRow],
        min_size=1,
        max_size=max_size,
        open=True,
        timeout=30,
        check=ConnectionPool.check_connection,
        kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": None},
    )


def migrate(db: Db) -> list[str]:
    """Apply migrations/*.sql in name order, each exactly once. Returns the ones applied now."""
    folder = resources.files("geo").joinpath("migrations")
    files = sorted((f for f in folder.iterdir() if f.name.endswith(".sql")), key=lambda f: f.name)
    applied: list[str] = []
    with db.connection() as conn, conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_MIGRATION_LOCK,))
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations "
            "(name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {row["name"] for row in conn.execute("SELECT name FROM schema_migrations")}
        for file in files:
            if file.name in done:
                continue
            conn.execute(file.read_text(encoding="utf-8").encode())
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (file.name,))
            applied.append(file.name)
    return applied


def ping(db: Db) -> None:
    """Raise if the database cannot answer a trivial query."""
    with db.connection() as conn:
        conn.execute("SELECT 1")
