"""Question groups ranked by how often and how recently they come up. Used by exports, drafts and the API."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from geo.db import Db

# A mention loses half its weight every 90 days.
HALF_LIFE_DAYS = 90
EXAMPLES = 3
TOP_GROUPS = 30  # exported, and the only ones considered for content
# A question asked under one video may be a reply to that video, not something people keep asking.
MIN_VIDEOS = 2

# Medicines, conditions and treatments: reported separately, never turned into content.
_MEDICAL = re.compile(
    r"minoxidil|finasteride|dutasteride|\bprp\b|transplant|alopecia|thyroid|pcos|pcod|hormon|medicine|medication|"
    r"tablet|prescription|steroid|injection|dermaroller|microneedl|pregnan|postpartum|childbirth|delivery|"
    r"breastfeed|\bbald|receding|hairline|pattern hair loss|androgen|\bgrade \d|regrow|chemo|side effect|cure|"
    r"disease|deficien|vitamin|supplement|ferritin|\bb12\b|an(a)?emi|blood test|fever|covid|dengue",
    re.IGNORECASE,
)


def is_medical(question: str) -> bool:
    return bool(_MEDICAL.search(question))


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

    @property
    def medical(self) -> bool:
        return is_medical(self.question)

    @property
    def recurring(self) -> bool:
        return self.videos >= MIN_VIDEOS


def group_label(group_id: int) -> str:
    return f"G-{group_id:04d}"


def ranked_groups(
    db: Db, limit: int | None = None, *, recurring: bool = False, medical: bool | None = None
) -> list[RankedGroup]:
    """One comment counts once per group. Comments deleted on YouTube don't count.

    `recurring` keeps groups asked under at least two videos. `medical` keeps only medical groups (True) or
    leaves them out (False).
    """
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
            """,
            (HALF_LIFE_DAYS, EXAMPLES),
        ).fetchall()
    groups = [RankedGroup(**row) for row in rows]
    groups = [
        g for g in groups if (g.recurring or not recurring) and (medical is None or g.medical == medical)
    ]
    return groups[:limit]


def content_groups(db: Db) -> list[RankedGroup]:
    """The top questions the brand can act on: asked under 2+ videos, not medical. Exported as questions.csv."""
    return ranked_groups(db, TOP_GROUPS, recurring=True, medical=False)
