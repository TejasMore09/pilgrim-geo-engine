"""What a signal source has to provide. YouTube is the first; a new one only needs these three methods."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


class SourceError(RuntimeError):
    """One request failed. The collector records it and moves on."""


class SourceQuotaError(SourceError):
    """The source's daily limit is used up. The collector stops and keeps what it has."""


class CommentsDisabledError(SourceError):
    """This thread has comments turned off, so it isn't worth checking again."""


@dataclass(frozen=True)
class Thread:
    """A discussion: a video, a post, a forum topic."""

    thread_id: str
    published_at: datetime | None


@dataclass(frozen=True)
class Comment:
    """Author names are left out on purpose: the system never needs them."""

    comment_id: str
    thread_id: str
    text: str
    published_at: datetime
    like_count: int
    url: str


class Source(Protocol):
    name: str

    def search(self, query: str, language: str, limit: int, published_after: datetime | None) -> list[Thread]:
        """Threads for a query: the most relevant ones, or the newest if `published_after` is given."""
        ...

    def comments(self, thread_id: str, max_pages: int) -> Iterator[list[Comment]]:
        """Pages of top-level comments, newest first."""
        ...

    def refresh(self, comment_ids: list[str]) -> dict[str, Comment]:
        """Current versions of known comments. Ones that no longer exist are missing from the result."""
        ...
