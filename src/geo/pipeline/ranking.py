"""Question groups ranked by how often and how recently they come up. Used by exports, drafts and the API."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from geo.db import Db

# A mention loses half its weight every 90 days.
HALF_LIFE_DAYS = 90
EXAMPLES = 3
TOP_GROUPS = 30  # exported, and the only ones considered for content


@dataclass(frozen=True)
class RankedGroup:
    id: int
    question: str
    topic: str
    mentions: int
    videos: int
    latest: datetime
    weight: float
    example_urls: list[str]

    @property
    def label(self) -> str:
        return group_label(self.id)


def group_label(group_id: int) -> str:
    return f"G-{group_id:04d}"


def ranked_groups(db: Db, limit: int | None = None) -> list[RankedGroup]:
    """One comment counts once per group. Comments deleted on YouTube don't count."""
    with db.connection() as conn:
        rows = conn.execute(
            """
            WITH mentions AS (
                SELECT DISTINCT s.group_id, c.comment_id, c.video_id, c.published_at, c.url
                FROM signals s JOIN comments c USING (comment_id)
                WHERE s.group_id IS NOT NULL AND c.available
            )
            SELECT g.id, g.question, g.topic,
                   count(*) AS mentions,
                   count(DISTINCT m.video_id) AS videos,
                   max(m.published_at) AS latest,
                   sum(0.5 ^ (extract(epoch FROM now() - m.published_at) / 86400.0 / %s))::float AS weight,
                   (array_agg(m.url ORDER BY m.published_at DESC, m.comment_id))[1:%s] AS example_urls
            FROM mentions m JOIN question_groups g ON g.id = m.group_id
            GROUP BY g.id
            ORDER BY weight DESC, g.id
            LIMIT %s
            """,
            (HALF_LIFE_DAYS, EXAMPLES, limit),
        ).fetchall()
    return [RankedGroup(**row) for row in rows]
