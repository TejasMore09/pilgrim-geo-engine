"""Gemini and Groq over HTTP: pacing, retries, timeouts and quota errors in one place.

Keys travel in headers only, never in URLs, and error messages carry the service's own text only.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from pydantic import BaseModel

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

MAX_ATTEMPTS = 5
# A longer wait than this means a daily limit, not a per-minute one: stop instead of sleeping.
MAX_WAIT_SECONDS = 150.0

Sleep = Callable[[float], None]
# Called after every successful request with (service, tokens).
UsageHook = Callable[[str, int], None]


class ApiError(RuntimeError):
    """The service refused or failed, after retries."""


class QuotaExhaustedError(ApiError):
    """A daily limit is used up, or the service asks for payment. Callers stop and keep what they have."""


class IncompleteAnswerError(ApiError):
    """The model stopped early (length, safety), so the answer can't be used."""


@dataclass(frozen=True)
class Source:
    url: str
    cited: bool


@dataclass(frozen=True)
class Answer:
    text: str
    tokens: int
    sources: list[Source] = field(default_factory=list)


class Pacer:
    """Spaces out calls so per-minute limits are respected before the service has to say no."""

    def __init__(self, min_interval: float, tokens_per_minute: int | None = None, sleep: Sleep = time.sleep):
        self._min_interval = min_interval
        self._tpm = tokens_per_minute
        self._sleep = sleep
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            delay = self._next - time.monotonic()
            if delay > 0:
                self._sleep(delay)
            self._next = time.monotonic() + self._min_interval

    def spent(self, tokens: int) -> None:
        """After a large call, wait long enough for the per-minute token allowance to refill."""
        if self._tpm:
            refill = tokens / self._tpm * 60 * 1.05
            self._next = max(self._next, time.monotonic() + refill)


def _error_message(response: httpx.Response) -> str:
    try:
        message = str(response.json()["error"]["message"])
    except (ValueError, KeyError, TypeError):
        message = response.text
    # Error texts are stored and shown on the Runs page, so account ids are taken out.
    message = re.sub(r"\b(org|proj|projects|user|key|gsk)[_/-]\w+", "[id removed]", message)
    return " ".join(message.split())[:300]


def _retry_after(response: httpx.Response) -> float | None:
    header = response.headers.get("retry-after")
    if header:
        try:
            return float(header)
        except ValueError:
            return None
    match = re.search(r'"retryDelay":\s*"([\d.]+)s"', response.text)
    return float(match.group(1)) if match else None


def _is_daily_limit(response: httpx.Response) -> bool:
    return bool(re.search(r"PerDay|per day|\(RPD\)|\(TPD\)", response.text))


class _Client:
    service: str

    def __init__(self, pacer: Pacer, http: httpx.Client | None, on_usage: UsageHook | None, sleep: Sleep):
        self._pacer = pacer
        self._http = http or httpx.Client(timeout=httpx.Timeout(120, connect=15))
        self._on_usage = on_usage
        self._sleep = sleep

    def _post(self, url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
        problem = "no response"
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._pacer.wait()
            backoff = min(2.0**attempt, 30.0)
            try:
                response = self._http.post(url, headers=headers, json=body)
            except httpx.TransportError as exc:
                problem = type(exc).__name__
                self._sleep(backoff)
                continue
            if response.is_success:
                data: dict[str, Any] = response.json()
                return data
            problem = f"HTTP {response.status_code}: {_error_message(response)}"
            if response.status_code == 402:  # this project only uses free tiers, so never pay to continue
                raise QuotaExhaustedError(
                    f"{self.service} asks for payment. Use a key from a project without billing. {problem}"
                )
            if response.status_code == 429:
                wait = _retry_after(response)
                if _is_daily_limit(response) or (wait or 0) > MAX_WAIT_SECONDS:
                    raise QuotaExhaustedError(f"{self.service} daily limit reached. {problem}")
                self._sleep((wait or backoff) + 1)
            elif response.status_code in (408, 500, 502, 503, 504):
                self._sleep(backoff)
            else:
                break
        raise ApiError(f"{self.service} failed. {problem}")

    def _record(self, service: str, tokens: int) -> None:
        self._pacer.spent(tokens)
        if self._on_usage:
            self._on_usage(service, tokens)


class Gemini(_Client):
    service = "gemini"

    def __init__(
        self,
        api_key: str,
        http: httpx.Client | None = None,
        on_usage: UsageHook | None = None,
        sleep: Sleep = time.sleep,
        min_interval: float = 4.3,  # 15 requests a minute, with a small margin
    ) -> None:
        super().__init__(Pacer(min_interval, sleep=sleep), http, on_usage, sleep)
        self._headers = {"x-goog-api-key": api_key}

    def generate(
        self,
        model: str,
        prompt: str,
        *,
        system: str = "",
        temperature: float = 0.2,
        max_tokens: int = 8192,
        schema: dict[str, Any] | None = None,
    ) -> Answer:
        config: dict[str, Any] = {"temperature": temperature, "maxOutputTokens": max_tokens}
        if schema:
            config |= {"responseMimeType": "application/json", "responseJsonSchema": schema}
        body: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": config,
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        data = self._post(f"{GEMINI_URL}/{model}:generateContent", self._headers, body)
        tokens = int(data.get("usageMetadata", {}).get("totalTokenCount", 0))
        self._record(model, tokens)

        candidate = (data.get("candidates") or [{}])[0]
        parts = candidate.get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
        reason = candidate.get("finishReason", "no candidate")
        if reason != "STOP" or not text:
            raise IncompleteAnswerError(f"{model} gave no complete answer ({reason})")
        return Answer(text=text, tokens=tokens)

    def generate_model[M: BaseModel](
        self, model: str, prompt: str, output: type[M], *, system: str = "", temperature: float = 0.0
    ) -> M:
        """Structured output. The reply is validated, so a malformed one raises instead of passing through."""
        answer = self.generate(
            model,
            prompt,
            system=system,
            temperature=temperature,
            max_tokens=32768,
            schema=output.model_json_schema(),
        )
        return output.model_validate_json(answer.text)

    def embed(self, model: str, texts: list[str], dimensions: int = 768) -> list[list[float]]:
        """Embeddings for comparing short questions with each other, in input order."""
        vectors: list[list[float]] = []
        for start in range(0, len(texts), 100):
            batch = texts[start : start + 100]
            requests = [
                {
                    "model": f"models/{model}",
                    "content": {"parts": [{"text": text}]},
                    "taskType": "SEMANTIC_SIMILARITY",
                    "outputDimensionality": dimensions,
                }
                for text in batch
            ]
            url = f"{GEMINI_URL}/{model}:batchEmbedContents"
            data = self._post(url, self._headers, {"requests": requests})
            self._record(model, 0)
            vectors += [e["values"] for e in data["embeddings"]]
        if len(vectors) != len(texts):
            raise ApiError(f"{model} returned {len(vectors)} embeddings for {len(texts)} texts")
        return vectors


class Groq(_Client):
    service = "groq"

    def __init__(
        self,
        api_key: str,
        http: httpx.Client | None = None,
        on_usage: UsageHook | None = None,
        sleep: Sleep = time.sleep,
        min_interval: float = 6.3,  # 10 requests a minute
        tokens_per_minute: int = 8000,
    ) -> None:
        super().__init__(Pacer(min_interval, tokens_per_minute, sleep), http, on_usage, sleep)
        self._headers = {"Authorization": f"Bearer {api_key}"}

    def chat(
        self,
        model: str,
        prompt: str,
        *,
        system: str = "",
        temperature: float = 0.2,
        max_tokens: int = 2048,
        search: bool = False,
    ) -> Answer:
        messages = [{"role": "system", "content": system}] if system else []
        body: dict[str, Any] = {
            "model": model,
            "messages": [*messages, {"role": "user", "content": prompt}],
            "temperature": temperature,
            "max_completion_tokens": max_tokens,
            "reasoning_effort": "low",
        }
        if search:
            body |= {"tools": [{"type": "browser_search"}], "tool_choice": "required"}
        data = self._post(GROQ_URL, self._headers, body)
        tokens = int(data.get("usage", {}).get("total_tokens", 0))
        self._record(model, tokens)

        choice = data["choices"][0]
        text = (choice["message"].get("content") or "").strip()
        if choice.get("finish_reason") != "stop" or not text:
            raise IncompleteAnswerError(f"{model} gave no complete answer ({choice.get('finish_reason')})")
        return Answer(text=text, tokens=tokens, sources=read_sources(choice["message"]))


def read_sources(message: dict[str, Any]) -> list[Source]:
    """Pages Groq's browser found. A page is 'cited' if the answer points at it with 【index†lines】."""
    cited_indexes = {int(n) for n in re.findall(r"【(\d+)†", message.get("content") or "")}
    cited: dict[str, bool] = {}
    for tool in message.get("executed_tools") or []:
        opened = tool.get("type") == "browser.open"
        for result in (tool.get("search_results") or {}).get("results") or []:
            url = str(result.get("url") or "")
            if url.startswith("http"):
                is_cited = opened and tool.get("index") in cited_indexes
                cited[url] = cited.get(url, False) or is_cited
    return [Source(url, flag) for url, flag in cited.items()]
