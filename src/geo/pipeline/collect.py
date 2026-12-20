"""Step 1: find videos, store new comments, and keep stored text within YouTube's 30-day rule."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from geo.config import Queries
from geo.db import Db
from geo.pipeline.runs import RunContext, StepResult, one
from geo.sources.base import Comment, CommentsDisabledError, Source, SourceError, SourceQuotaError, Thread

log = logging.getLogger(__name__)

# Text must be refreshed or removed within 30 days. Refreshing at 21 leaves a spare weekly run.
REFRESH_AFTER_DAYS = 21
PURGE_AFTER_DAYS = 29


def collect(ctx: RunContext, source: Source, config: Queries) -> StepResult:
    result = StepResult(counts={"videos_new": 0, "videos_checked": 0, "comments_new": 0, "comments_seen": 0})
    _refresh_old_text(ctx.db, source, result)
    try:
        _search(ctx, source, config, result)
        _read_comments(ctx, source, config, result)
    except SourceQuotaError as exc:
        result.errors.append(f"Stopped early: {exc}")
    return result


def _add(result: StepResult, key: str, amount: int = 1) -> None:
    result.counts[key] = int(result.counts.get(key, 0)) + amount


# ---------- videos ----------


def _search(ctx: RunContext, source: Source, config: Queries, result: StepResult) -> None:
    recent = datetime.now(UTC) - timedelta(days=config.limits.recent_upload_days)
    for query in config.queries:
        for published_after in (None, recent):
            try:
                threads = source.search(
                    query.text, query.language, config.limits.videos_per_search, published_after
                )
            except SourceQuotaError as exc:
                # Search has its own quota, so comments on known videos can still be read.
                result.errors.append(str(exc))
                return
            except SourceError as exc:
                result.errors.append(f"search '{query.text}': {exc}")
                continue
            _add(result, "videos_new", _save_videos(ctx, source.name, query.text, threads))
        ctx.beat()


def _save_videos(ctx: RunContext, source: str, query: str, threads: list[Thread]) -> int:
    new = 0
    with ctx.db.connection() as conn:
        for thread in threads:
            cursor = conn.execute(
                "INSERT INTO videos (video_id, source, query, published_at, first_run_id) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (video_id) DO NOTHING",
                (thread.thread_id, source, query, thread.published_at, ctx.run_id),
            )
            new += cursor.rowcount
    return new


# ---------- comments ----------


def _read_comments(ctx: RunContext, source: Source, config: Queries, result: StepResult) -> None:
    with ctx.db.connection() as conn:
        # Never-checked videos first, then the ones checked longest ago.
        rows = conn.execute(
            "SELECT video_id FROM videos WHERE source = %s AND NOT comments_disabled "
            "ORDER BY last_checked_at NULLS FIRST, published_at DESC NULLS LAST",
            (source.name,),
        ).fetchall()
    for row in rows:
        if int(result.counts["comments_new"]) >= config.limits.max_new_comments_per_run:
            log.info("reached the limit of new comments for one run")
            return
        video_id = row["video_id"]
        disabled = False
        try:
            _read_video(ctx, source, video_id, config.limits.comment_pages_per_video, result)
        except CommentsDisabledError:
            disabled = True
            _add(result, "videos_comments_disabled")
        except SourceQuotaError:
            raise
        except SourceError as exc:
            result.errors.append(f"video {video_id}: {exc}")
            continue
        _add(result, "videos_checked")
        with ctx.db.connection() as conn:
            conn.execute(
                "UPDATE videos SET last_checked_at = now(), comments_disabled = %s WHERE video_id = %s",
                (disabled, video_id),
            )
        ctx.beat()


def _read_video(ctx: RunContext, source: Source, video_id: str, max_pages: int, result: StepResult) -> None:
    for page in source.comments(video_id, max_pages):
        new = _save_comments(ctx, source.name, page)
        _add(result, "comments_new", new)
        _add(result, "comments_seen", len(page) - new)
        # Pages are newest first, so a page with a known comment means the rest is already stored.
        if new < len(page):
            return


def _save_comments(ctx: RunContext, source: str, comments: list[Comment]) -> int:
    if not comments:
        return 0
    with ctx.db.connection() as conn, conn.transaction():
        known = one(
            conn.execute(
                "SELECT count(*) AS n FROM comments WHERE comment_id = ANY(%s)",
                ([c.comment_id for c in comments],),
            ).fetchone()
        )["n"]
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO comments (comment_id, source, video_id, url, body, published_at, like_count, first_run_id) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (comment_id) DO NOTHING",
                [
                    (
                        c.comment_id,
                        source,
                        c.thread_id,
                        c.url,
                        c.text,
                        c.published_at,
                        c.like_count,
                        ctx.run_id,
                    )
                    for c in comments
                ],
            )
    return len(comments) - int(known)


# ---------- 30-day rule ----------


def _refresh_old_text(db: Db, source: Source, result: StepResult) -> None:
    """Re-read text that is getting old. Deleted comments lose their text and stop counting as mentions."""
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT comment_id FROM comments WHERE source = %s AND body IS NOT NULL "
            "AND text_fetched_at < now() - make_interval(days => %s) ORDER BY text_fetched_at",
            (source.name, REFRESH_AFTER_DAYS),
        ).fetchall()
    ids = [r["comment_id"] for r in rows]
    for start in range(0, len(ids), 50):
        batch = ids[start : start + 50]
        try:
            current = source.refresh(batch)
        except SourceError as exc:
            result.errors.append(f"refresh: {exc}")
            break
        with db.connection() as conn, conn.transaction():
            for comment_id in batch:
                comment = current.get(comment_id)
                conn.execute(
                    "UPDATE comments SET body = %s, like_count = %s, available = %s, text_fetched_at = now() "
                    "WHERE comment_id = %s",
                    (
                        comment.text if comment else None,
                        comment.like_count if comment else None,
                        comment is not None,
                        comment_id,
                    ),
                )
        _add(result, "comments_refreshed", len(current))
        _add(result, "comments_deleted_at_source", len(batch) - len(current))
    purged = purge_expired_text(db)
    if purged:
        _add(result, "comments_text_purged", purged)


def purge_expired_text(db: Db) -> int:
    """Safety net for when refreshing fails: text past the limit is removed. The row and its link stay."""
    with db.connection() as conn:
        return conn.execute(
            "UPDATE comments SET body = NULL, like_count = NULL "
            "WHERE body IS NOT NULL AND text_fetched_at < now() - make_interval(days => %s)",
            (PURGE_AFTER_DAYS,),
        ).rowcount
