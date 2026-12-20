from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from geo.config import Queries
from geo.db import Db
from geo.pipeline.collect import collect
from geo.pipeline.runs import RunContext, start_run
from geo.sources.base import Comment, CommentsDisabledError, SourceError, SourceQuotaError, Thread
from geo.sources.youtube import YouTube

NOW = datetime.now(UTC)
CONFIG = Queries.model_validate(
    {
        "queries": [{"text": "hair fall", "language": "en"}],
        "limits": {
            "videos_per_search": 5,
            "comment_pages_per_video": 2,
            "max_new_comments_per_run": 100,
            "recent_upload_days": 60,
        },
    }
)


def comment(cid: str, video: str = "v1") -> Comment:
    return Comment(cid, video, f"text of {cid}", NOW, 1, f"https://youtube.com/watch?v={video}&lc={cid}")


class FakeSource:
    name = "youtube"

    def __init__(self, pages: dict[str, list[list[Comment]] | Exception]) -> None:
        self.pages = pages
        self.pages_read = 0
        self.current: dict[str, Comment] = {}

    def search(self, query: str, language: str, limit: int, published_after: datetime | None) -> list[Thread]:
        return [Thread(v, NOW) for v in self.pages]

    def comments(self, thread_id: str, max_pages: int) -> Iterator[list[Comment]]:
        pages = self.pages[thread_id]
        if isinstance(pages, Exception):
            raise pages
        for page in pages[:max_pages]:
            self.pages_read += 1
            yield page

    def refresh(self, comment_ids: list[str]) -> dict[str, Comment]:
        return {c: self.current[c] for c in comment_ids if c in self.current}


@pytest.fixture
def ctx(db: Db) -> RunContext:
    return start_run(db, "cli")


def count(db: Db, where: str = "true") -> int:
    with db.connection() as conn:
        row = conn.execute(f"SELECT count(*) AS n FROM comments WHERE {where}").fetchone()
    assert row is not None
    return int(row["n"])


def test_second_run_adds_only_new_comments(db: Db, ctx: RunContext) -> None:
    source = FakeSource({"v1": [[comment("a"), comment("b")]]})
    assert collect(ctx, source, CONFIG).counts["comments_new"] == 2
    source.pages["v1"] = [[comment("c"), comment("a"), comment("b")]]
    second = collect(ctx, source, CONFIG)
    assert (second.counts["comments_new"], second.counts["comments_seen"]) == (1, 2)
    assert second.counts["videos_new"] == 0
    assert count(db) == 3


def test_stops_reading_at_the_first_known_comment(ctx: RunContext) -> None:
    source = FakeSource({"v1": [[comment("a")], [comment("b")]]})
    collect(ctx, source, CONFIG)
    assert source.pages_read == 2
    collect(ctx, source, CONFIG)
    assert source.pages_read == 3


def test_one_bad_video_does_not_stop_the_others(db: Db, ctx: RunContext) -> None:
    source = FakeSource(
        {"v1": SourceError("HTTP 404"), "v2": CommentsDisabledError("off"), "v3": [[comment("a", "v3")]]}
    )
    result = collect(ctx, source, CONFIG)
    assert count(db) == 1
    assert result.errors == ["video v1: HTTP 404"]
    with db.connection() as conn:
        rows = conn.execute("SELECT video_id FROM videos WHERE comments_disabled").fetchall()
    assert [r["video_id"] for r in rows] == ["v2"]


def test_quota_error_keeps_what_was_collected(db: Db, ctx: RunContext) -> None:
    source = FakeSource({"v1": [[comment("a")]]})
    collect(ctx, source, CONFIG)
    source.pages = {"v0": SourceQuotaError("limit"), **source.pages}
    result = collect(ctx, source, CONFIG)
    assert "Stopped early" in result.errors[0]
    assert count(db) == 1


def test_old_text_is_refreshed_and_deleted_comments_lose_it(db: Db, ctx: RunContext) -> None:
    source = FakeSource({"v1": [[comment("a"), comment("b")]]})
    collect(ctx, source, CONFIG)
    with db.connection() as conn:
        conn.execute("UPDATE comments SET text_fetched_at = now() - interval '22 days'")
    source.current = {"a": comment("a")}
    collect(ctx, source, CONFIG)
    assert count(db, "comment_id = 'a' AND body IS NOT NULL AND available") == 1
    assert count(db, "comment_id = 'b' AND body IS NULL AND NOT available") == 1


def test_text_is_purged_before_30_days_even_if_refresh_fails(
    db: Db, ctx: RunContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = FakeSource({"v1": [[comment("a")]]})
    collect(ctx, source, CONFIG)
    with db.connection() as conn:
        conn.execute("UPDATE comments SET text_fetched_at = %s", (NOW - timedelta(days=29, hours=1),))

    def broken(_: list[str]) -> dict[str, Comment]:
        raise SourceError("down")

    monkeypatch.setattr(source, "refresh", broken)
    collect(ctx, source, CONFIG)
    assert count(db, "body IS NULL") == 1
    # The purged comment is still known, so it isn't collected again.
    assert count(db) == 1


# ---------- YouTube client ----------


def youtube(*responses: httpx.Response) -> tuple[YouTube, list[httpx.Request]]:
    seen: list[httpx.Request] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return queue.pop(0)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    return YouTube("secret-key", http=http, sleep=lambda _: None), seen


def failure(status: int, reason: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"message": "x", "errors": [{"reason": reason}]}})


def test_youtube_comment_has_a_direct_link_and_no_author() -> None:
    item = {
        "snippet": {
            "topLevelComment": {
                "id": "c1",
                "snippet": {
                    "textDisplay": "Does it work?",
                    "publishedAt": "2026-12-01T10:00:00Z",
                    "likeCount": 4,
                    "authorDisplayName": "@someone",
                },
            }
        }
    }
    client, seen = youtube(httpx.Response(200, json={"items": [item]}))
    [[found]] = list(client.comments("vid", 2))
    assert found.url == "https://www.youtube.com/watch?v=vid&lc=c1"
    assert "someone" not in repr(found)
    assert "secret-key" not in str(seen[0].url)


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (failure(403, "quotaExceeded"), SourceQuotaError),
        (failure(403, "commentsDisabled"), CommentsDisabledError),
        (failure(404, "videoNotFound"), SourceError),
    ],
)
def test_youtube_errors_are_told_apart(response: httpx.Response, error: type[Exception]) -> None:
    client, _ = youtube(response)
    with pytest.raises(error):
        list(client.comments("vid", 1))


def test_youtube_retries_server_errors() -> None:
    client, seen = youtube(failure(503, "backendError"), httpx.Response(200, json={"items": []}))
    assert client.search("q", "en", 5, None) == []
    assert len(seen) == 2
