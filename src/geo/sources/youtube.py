"""YouTube Data API v3: search videos, then read their public top-level comments.

Quota (checked 2026-12-20): search has its own limit of 100 calls a day. Other reads cost 1 unit each
out of 10,000 a day.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import httpx

from geo.sources.base import Comment, CommentsDisabledError, SourceError, SourceQuotaError, Thread

API = "https://www.googleapis.com/youtube/v3"
ATTEMPTS = 4
QUOTA_REASONS = {"quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded"}


class YouTube:
    name = "youtube"

    def __init__(
        self,
        api_key: str,
        http: httpx.Client | None = None,
        on_usage: Callable[[str, int], None] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http = http or httpx.Client(timeout=30)
        self._headers = {"x-goog-api-key": api_key}
        self._on_usage = on_usage
        self._sleep = sleep

    def search(self, query: str, language: str, limit: int, published_after: datetime | None) -> list[Thread]:
        params: dict[str, Any] = {
            "part": "snippet",
            "type": "video",
            "q": query,
            "maxResults": limit,
            "regionCode": "IN",
            "relevanceLanguage": language,
            "order": "date" if published_after else "relevance",
        }
        if published_after:
            params["publishedAfter"] = published_after.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        data = self._get("search", params)
        return [
            Thread(item["id"]["videoId"], _time(item["snippet"].get("publishedAt")))
            for item in data.get("items", [])
            if item.get("id", {}).get("videoId")
        ]

    def comments(self, thread_id: str, max_pages: int) -> Iterator[list[Comment]]:
        token: str | None = None
        for _ in range(max_pages):
            params: dict[str, Any] = {
                "part": "snippet",
                "videoId": thread_id,
                "maxResults": 100,
                "order": "time",
                "textFormat": "plainText",
            }
            if token:
                params["pageToken"] = token
            data = self._get("commentThreads", params)
            items = [item["snippet"]["topLevelComment"] for item in data.get("items", [])]
            yield [_comment(item, thread_id) for item in items]
            token = data.get("nextPageToken")
            if not token:
                return

    def refresh(self, comment_ids: list[str]) -> dict[str, Comment]:
        found: dict[str, Comment] = {}
        for start in range(0, len(comment_ids), 50):
            batch = comment_ids[start : start + 50]
            params = {"part": "snippet", "id": ",".join(batch), "textFormat": "plainText", "maxResults": 100}
            for item in self._get("comments", params).get("items", []):
                found[item["id"]] = _comment(item, item["snippet"].get("videoId", ""))
        return found

    def _get(self, resource: str, params: dict[str, Any]) -> dict[str, Any]:
        problem = "no response"
        for attempt in range(1, ATTEMPTS + 1):
            try:
                response = self._http.get(f"{API}/{resource}", params=params, headers=self._headers)
            except httpx.TransportError as exc:
                problem = type(exc).__name__
                self._sleep(2.0**attempt)
                continue
            if self._on_usage:
                self._on_usage(f"youtube.{resource}", 1)
            if response.is_success:
                data: dict[str, Any] = response.json()
                return data
            reason, message = _error(response)
            problem = f"HTTP {response.status_code} {reason}: {message}"
            if reason in QUOTA_REASONS:
                raise SourceQuotaError(f"YouTube {resource} limit reached ({reason})")
            if reason == "commentsDisabled":
                raise CommentsDisabledError("comments are disabled")
            if response.status_code < 500:
                break
            self._sleep(2.0**attempt)
        raise SourceError(f"YouTube {resource} failed. {problem}")


def _error(response: httpx.Response) -> tuple[str, str]:
    try:
        error = response.json()["error"]
        reason = (error.get("errors") or [{}])[0].get("reason", "unknown")
        return str(reason), " ".join(str(error.get("message", "")).split())[:200]
    except (ValueError, KeyError, TypeError, AttributeError):
        return "unknown", ""


def _time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _comment(item: dict[str, Any], video_id: str) -> Comment:
    snippet = item["snippet"]
    return Comment(
        comment_id=item["id"],
        thread_id=video_id,
        text=snippet.get("textDisplay", ""),
        published_at=datetime.fromisoformat(snippet["publishedAt"]),
        like_count=int(snippet.get("likeCount", 0)),
        url=f"https://www.youtube.com/watch?v={video_id}&lc={item['id']}",
    )
