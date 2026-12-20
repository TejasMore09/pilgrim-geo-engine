"""Shared fixtures. Database tests run on a real Postgres, but only ever on a local throwaway one."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from psycopg.conninfo import conninfo_to_dict

from geo.db import Db, make_pool, migrate


def _local_test_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "")
    if not url:
        if os.environ.get("CI"):
            pytest.fail("TEST_DATABASE_URL must be set in CI")
        pytest.skip("TEST_DATABASE_URL is not set")
    # These tests wipe the database, so a remote host is refused outright.
    if conninfo_to_dict(url).get("host") not in ("localhost", "127.0.0.1"):
        pytest.fail("TEST_DATABASE_URL must point at a local database")
    return url


@pytest.fixture
def empty_db() -> Iterator[Db]:
    with make_pool(_local_test_url()) as pool:
        with pool.connection() as conn:
            conn.execute("DROP SCHEMA public CASCADE")
            conn.execute("CREATE SCHEMA public")
        yield pool


@pytest.fixture
def db(empty_db: Db) -> Db:
    migrate(empty_db)
    return empty_db
