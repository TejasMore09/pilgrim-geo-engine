from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from geo.llm import ApiError, Gemini, Groq, IncompleteAnswerError, QuotaExhaustedError, Source, read_sources

GEMINI_OK = {
    "candidates": [{"content": {"parts": [{"text": "Use a mild shampoo."}]}, "finishReason": "STOP"}],
    "usageMetadata": {"totalTokenCount": 42},
}


def client(*responses: httpx.Response | Exception) -> tuple[httpx.Client, list[httpx.Request]]:
    seen: list[httpx.Request] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def gemini(http: httpx.Client, sleep: Callable[[float], None] = lambda _: None, **kwargs: Any) -> Gemini:
    return Gemini("secret-key", http=http, sleep=sleep, min_interval=0, **kwargs)


def test_key_is_sent_in_a_header_never_in_the_url() -> None:
    http, seen = client(httpx.Response(200, json=GEMINI_OK))
    assert gemini(http).generate("m", "q").text == "Use a mild shampoo."
    assert "secret-key" not in str(seen[0].url)
    assert seen[0].headers["x-goog-api-key"] == "secret-key"


def test_short_rate_limit_and_dropped_connection_are_retried() -> None:
    waits: list[float] = []
    used: list[tuple[str, int]] = []
    http, seen = client(
        httpx.Response(429, headers={"retry-after": "7"}, json={"error": {"message": "slow down"}}),
        httpx.ConnectError("boom"),
        httpx.Response(503, json={"error": {"message": "overloaded"}}),
        httpx.Response(200, json=GEMINI_OK),
    )
    gemini(http, waits.append, on_usage=lambda s, t: used.append((s, t))).generate("m", "q")
    assert len(seen) == 4
    assert waits[0] == 8
    assert used == [("m", 42)]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(429, json={"error": {"message": "Quota: GenerateRequestsPerDayPerProject"}}),
        httpx.Response(429, headers={"retry-after": "900"}, json={"error": {"message": "limit"}}),
        httpx.Response(402, json={"error": {"message": "Your prepayment credits are depleted."}}),
    ],
)
def test_daily_limit_or_payment_stops_at_once(response: httpx.Response) -> None:
    http, seen = client(response)
    with pytest.raises(QuotaExhaustedError):
        gemini(http).generate("m", "q")
    assert len(seen) == 1


def test_bad_request_is_not_retried() -> None:
    http, seen = client(httpx.Response(400, json={"error": {"message": "bad field"}}))
    with pytest.raises(ApiError, match="bad field"):
        gemini(http).generate("m", "q")
    assert len(seen) == 1


def test_cut_off_answer_is_rejected() -> None:
    cut = json.loads(json.dumps(GEMINI_OK))
    cut["candidates"][0]["finishReason"] = "MAX_TOKENS"
    http, _ = client(httpx.Response(200, json=cut))
    with pytest.raises(IncompleteAnswerError):
        gemini(http).generate("m", "q")


def test_groq_search_returns_cited_and_seen_sources() -> None:
    message = {
        "content": "Massage for two minutes【1†L84-L88】.",
        "executed_tools": [
            {
                "type": "browser_search",
                "index": 0,
                "search_results": {"results": [{"url": "https://a.in/x"}, {"url": "https://b.com/y"}]},
            },
            {"type": "browser.open", "index": 1, "search_results": {"results": [{"url": "https://a.in/x"}]}},
        ],
    }
    reply = {"choices": [{"message": message, "finish_reason": "stop"}], "usage": {"total_tokens": 10}}
    http, seen = client(httpx.Response(200, json=reply))
    answer = Groq("k", http=http, sleep=lambda _: None, min_interval=0).chat("m", "q", search=True)
    assert answer.sources == [Source("https://a.in/x", True), Source("https://b.com/y", False)]
    assert json.loads(seen[0].content)["tools"] == [{"type": "browser_search"}]


def test_answer_without_tools_has_no_sources() -> None:
    assert read_sources({"content": "Plain answer."}) == []


@pytest.mark.parametrize("search_results", [None, {}, {"results": None}, {"results": []}])
def test_search_without_results_is_not_an_error(search_results: Any) -> None:
    tool = {"type": "browser_search", "index": 0, "search_results": search_results}
    assert read_sources({"content": "Answer.", "executed_tools": [tool]}) == []


def test_account_ids_are_removed_from_errors() -> None:
    http, _ = client(httpx.Response(400, json={"error": {"message": "Failed in organization `org_01abc`"}}))
    with pytest.raises(ApiError) as error:
        gemini(http).generate("m", "q")
    assert "org_01abc" not in str(error.value)
