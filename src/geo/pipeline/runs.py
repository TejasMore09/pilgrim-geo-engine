"""Run bookkeeping: one active run at a time, and a record of what each step did and what failed."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from psycopg import Connection, errors
from psycopg.types.json import Jsonb

from geo.db import Db

log = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")
Trigger = Literal["schedule", "manual", "api", "cli"]

# A run that hasn't reported for this long has died (a cancelled workflow, a lost connection).
STALE_AFTER = "20 minutes"


class RunActiveError(RuntimeError):
    """Another run is still working."""


@dataclass
class StepResult:
    """What a step did. `errors` are problems it worked around; what succeeded is already saved."""

    counts: dict[str, int | float | str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    skipped: bool = False


@dataclass(frozen=True)
class RunContext:
    db: Db
    run_id: int

    def beat(self) -> None:
        """Tell other processes this run is still alive."""
        with self.db.connection() as conn:
            conn.execute("UPDATE runs SET heartbeat_at = now() WHERE id = %s", (self.run_id,))


Step = Callable[[RunContext], StepResult]


def today_ist() -> date:
    """Run dates follow the brand team's calendar, not the server's."""
    return datetime.now(IST).date()


def close_stale_runs(conn: Connection[Any]) -> None:
    """Mark runs that stopped reporting as failed, with their unfinished steps. GitHub cancels a job at 2 hours
    without telling the database, so without this a cancelled run would show as running for ever."""
    conn.execute(
        f"UPDATE run_steps SET status = 'failed', finished_at = now(), "
        f"errors = errors || '[\"Stopped reporting: the job was cancelled or lost its connection.\"]'::jsonb "
        f"WHERE status = 'running' AND run_id IN (SELECT id FROM runs WHERE status = 'running' "
        f"AND heartbeat_at < now() - interval '{STALE_AFTER}')"
    )
    conn.execute(
        f"UPDATE runs SET status = 'failed', finished_at = now() "
        f"WHERE status = 'running' AND heartbeat_at < now() - interval '{STALE_AFTER}'"
    )


def start_run(db: Db, trigger: Trigger, workflow_url: str | None = None) -> RunContext:
    with db.connection() as conn:
        close_stale_runs(conn)
        try:
            row = conn.execute(
                "INSERT INTO runs (trigger, status, workflow_url) VALUES (%s, 'running', %s) RETURNING id",
                (trigger, workflow_url),
            ).fetchone()
        except errors.UniqueViolation as exc:
            raise RunActiveError("Another run is still in progress") from exc
    assert row is not None
    return RunContext(db=db, run_id=row["id"])


def run_steps(ctx: RunContext, steps: dict[str, Step]) -> str:
    """Run steps in order. A failed step is recorded and the next one still runs on the data there is."""
    statuses: list[str] = []
    try:
        for name, step in steps.items():
            statuses.append(_run_step(ctx, name, step))
    except BaseException:
        _finish(ctx, "failed")
        raise
    worked = [s for s in statuses if s in ("succeeded", "skipped")]
    if len(worked) == len(statuses):
        status = "succeeded"
    else:
        status = "failed" if all(s == "failed" for s in statuses) else "partial"
    _finish(ctx, status)
    return status


def _run_step(ctx: RunContext, name: str, step: Step) -> str:
    with ctx.db.connection() as conn:
        conn.execute(
            "INSERT INTO run_steps (run_id, step, status) VALUES (%s, %s, 'running') "
            "ON CONFLICT (run_id, step) DO UPDATE SET status = 'running', started_at = now(), finished_at = NULL",
            (ctx.run_id, name),
        )
    ctx.beat()
    log.info("step %s started", name)
    try:
        result = step(ctx)
        status = "skipped" if result.skipped else "partial" if result.errors else "succeeded"
    except Exception as exc:
        log.exception("step %s failed", name)
        result = StepResult(errors=[f"{type(exc).__name__}: {exc}"[:500]])
        status = "failed"
    with ctx.db.connection() as conn:
        conn.execute(
            "UPDATE run_steps SET status = %s, finished_at = now(), counts = %s, errors = %s "
            "WHERE run_id = %s AND step = %s",
            (status, Jsonb(result.counts), Jsonb(result.errors[:50]), ctx.run_id, name),
        )
    log.info("step %s %s %s", name, status, result.counts)
    for error in result.errors:
        log.warning("step %s: %s", name, error)
    return status


def _finish(ctx: RunContext, status: str) -> None:
    with ctx.db.connection() as conn:
        conn.execute(
            "UPDATE runs SET status = %s, finished_at = now(), heartbeat_at = now() WHERE id = %s",
            (status, ctx.run_id),
        )


def record_usage(db: Db, service: str, units: int) -> None:
    """Add one call to today's usage (UTC day)."""
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO api_usage (day, service, calls, units) VALUES (%s, %s, 1, %s) "
            "ON CONFLICT (day, service) DO UPDATE "
            "SET calls = api_usage.calls + 1, units = api_usage.units + EXCLUDED.units",
            (datetime.now(UTC).date(), service, units),
        )


def one(row: dict[str, Any] | None) -> dict[str, Any]:
    """For queries that always return a row."""
    if row is None:
        raise LookupError("expected a row")
    return row
