from __future__ import annotations

import pytest
from psycopg import errors

from geo.db import Db, migrate


def test_migrations_apply_once(empty_db: Db) -> None:
    assert migrate(empty_db)[0] == "001_init.sql"
    assert migrate(empty_db) == []


def test_only_one_run_can_be_active(db: Db) -> None:
    with db.connection() as conn:
        conn.execute("INSERT INTO runs (trigger, status) VALUES ('cli', 'succeeded'), ('cli', 'running')")
        with pytest.raises(errors.UniqueViolation):
            conn.execute("INSERT INTO runs (trigger, status) VALUES ('schedule', 'running')")


def test_one_trend_measurement_per_day_but_many_checks(db: Db) -> None:
    insert = "INSERT INTO sov_measurements (run_date, kind, question_set) VALUES ('2026-12-21', %s, 'abc')"
    with db.connection() as conn:
        conn.execute(insert, ("trend",))
        conn.execute(insert, ("check",))
        conn.execute(insert, ("check",))
        with pytest.raises(errors.UniqueViolation):
            conn.execute(insert, ("trend",))
