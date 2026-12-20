"""Share of voice: ask each model the same fixed questions and count which brands it names.

Method
- 20 buyer questions, each asked 3 times per model, with the same prompt and settings every week.
- A brand counts for a question when it appears in at least 2 of the 3 answers. One-off mentions don't
  count, which keeps the weekly number steady. `total_questions` is the number of questions answered.
- Stability: of the brand/question pairs with at least one mention, the share where all 3 answers agree.
- One 'trend' measurement per day. Running again resumes it: only missing answers are asked for.
  A 'check' measurement is an extra same-day repeat for testing stability, kept out of the trend.
- A separate citations sample asks each question once with web search, to see which sites are cited.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from typing import Literal
from urllib.parse import urlparse

from geo.brands import BrandDetector
from geo.config import BuyerQuestion, BuyerQuestions
from geo.db import Db
from geo.llm import Answer, ApiError, QuotaExhaustedError
from geo.pipeline.runs import RunContext, StepResult, one, today_ist

log = logging.getLogger(__name__)

REPEATS = 3
TEMPERATURE = 0.2
SYSTEM_PROMPT = "You are helping a shopper in India. Answer in under 200 words."

# Shown as the brand in stability figures that cover all brands together.
ALL_BRANDS = "ALL"

Kind = Literal["trend", "check"]
Ask = Callable[[str], Answer]


@dataclass(frozen=True)
class Series:
    """One model with one setup. `label` is what people see, so it always says grounded or not."""

    key: str
    label: str
    grounded: bool
    repeats: int
    provider: str  # series of one provider share its rate limit, so they run one after another
    ask: Ask


@dataclass(frozen=True)
class Job:
    series: Series
    question: BuyerQuestion
    repeat: int


# ---------- measurement ----------


def open_measurement(db: Db, run_id: int, questions: BuyerQuestions, kind: Kind, day: date) -> int:
    """Today's measurement, created if there isn't one. Reruns on the same day continue the same one."""
    with db.connection() as conn:
        if kind == "trend":
            conn.execute(
                "INSERT INTO sov_measurements (run_id, run_date, kind, question_set) "
                "VALUES (%s, %s, 'trend', %s) ON CONFLICT (run_date) WHERE kind = 'trend' DO NOTHING",
                (run_id, day, questions.fingerprint),
            )
            row = conn.execute(
                "SELECT id, question_set FROM sov_measurements WHERE run_date = %s AND kind = 'trend'", (day,)
            ).fetchone()
            if one(row)["question_set"] != questions.fingerprint:
                raise ValueError(
                    "The buyer questions changed after today's measurement started. Restore them, or wait "
                    "until tomorrow so one measurement never mixes two question sets."
                )
        else:
            row = conn.execute(
                "INSERT INTO sov_measurements (run_id, run_date, kind, question_set) "
                "VALUES (%s, %s, 'check', %s) RETURNING id",
                (run_id, day, questions.fingerprint),
            ).fetchone()
    return int(one(row)["id"])


def missing_jobs(db: Db, measurement_id: int, questions: BuyerQuestions, series: Series) -> list[Job]:
    """Unanswered questions, in rounds, so an interrupted run covers every question evenly."""
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT question_id, repeat FROM sov_answers WHERE measurement_id = %s AND series = %s",
            (measurement_id, series.key),
        ).fetchall()
    done = {(r["question_id"], r["repeat"]) for r in rows}
    return [
        Job(series, question, repeat)
        for repeat in range(1, series.repeats + 1)
        for question in questions.questions
        if (question.id, repeat) not in done
    ]


def save_answer(db: Db, measurement_id: int, job: Job, answer: Answer, detector: BrandDetector) -> None:
    """The answer, its brand mentions and its sources are saved together or not at all."""
    with db.connection() as conn, conn.transaction():
        row = conn.execute(
            "INSERT INTO sov_answers (measurement_id, series, model, grounded, question_id, question, repeat, answer) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (measurement_id, series, question_id, repeat) DO NOTHING RETURNING id",
            (
                measurement_id,
                job.series.key,
                job.series.label,
                job.series.grounded,
                job.question.id,
                job.question.text,
                job.repeat,
                answer.text,
            ),
        ).fetchone()
        if row is None:  # another process saved it first
            return
        for mention in detector.find(answer.text):
            conn.execute(
                "INSERT INTO sov_mentions (answer_id, brand, matched) VALUES (%s, %s, %s)",
                (row["id"], mention.brand, mention.matched),
            )
        for source in answer.sources:
            conn.execute(
                "INSERT INTO sov_citations (answer_id, url, domain, cited) VALUES (%s, %s, %s, %s) "
                "ON CONFLICT DO NOTHING",
                (row["id"], source.url, domain_of(source.url), source.cited),
            )


def domain_of(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def _ask_all(ctx: RunContext, measurement_id: int, jobs: list[Job], detector: BrandDetector) -> list[str]:
    """Ask one provider's questions in order. A failed question is recorded and the rest continue."""
    problems: list[str] = []
    for number, job in enumerate(jobs, start=1):
        try:
            answer = job.series.ask(job.question.text)
        except QuotaExhaustedError as exc:
            problems.append(f"{job.series.label}: stopped with {len(jobs) - number + 1} calls left. {exc}")
            break
        except (ApiError, LookupError, TypeError, ValueError) as exc:
            # Includes replies in an unexpected shape: one odd answer must not end the measurement.
            problem = str(exc) if isinstance(exc, ApiError) else f"unreadable reply ({type(exc).__name__})"
            problems.append(f"{job.series.label} {job.question.id} repeat {job.repeat}: {problem}")
            continue
        save_answer(ctx.db, measurement_id, job, answer, detector)
        ctx.beat()
        log.info(
            "%s %s repeat %d saved (%d/%d)", job.series.key, job.question.id, job.repeat, number, len(jobs)
        )
    return problems


def measure(
    ctx: RunContext,
    questions: BuyerQuestions,
    detector: BrandDetector,
    brand_names: list[str],
    series: list[Series],
    *,
    kind: Kind = "trend",
    day: date | None = None,
    measurement_id: int | None = None,
) -> StepResult:
    """Run or resume a measurement, then recompute its scores from the stored answers."""
    if measurement_id is None:
        measurement_id = open_measurement(ctx.db, ctx.run_id, questions, kind, day or today_ist())

    queues: dict[str, list[Job]] = defaultdict(list)
    for s in series:
        queues[s.provider] += missing_jobs(ctx.db, measurement_id, questions, s)
    planned = sum(len(jobs) for jobs in queues.values())

    with ThreadPoolExecutor(max_workers=max(1, len(queues))) as pool:
        futures = [pool.submit(_ask_all, ctx, measurement_id, jobs, detector) for jobs in queues.values()]
        problems = [problem for future in futures for problem in future.result()]

    rows = score(ctx.db, measurement_id, brand_names)
    left = {s.key: len(missing_jobs(ctx.db, measurement_id, questions, s)) for s in series}
    # The optional citations sample never holds up the trend.
    trend_series = [s for s in series if not s.grounded]
    if trend_series:
        complete = all(left[s.key] == 0 for s in trend_series)
        with ctx.db.connection() as conn:
            conn.execute(
                "UPDATE sov_measurements SET status = %s WHERE id = %s",
                ("complete" if complete else "open", measurement_id),
            )
    return StepResult(
        counts={
            "measurement_id": measurement_id,
            "new_answers": planned - sum(left.values()),
            "already_stored": sum(s.repeats * len(questions.questions) for s in series) - planned,
            "missing_answers": sum(left.values()),
            "score_rows": rows,
        },
        errors=problems,
        skipped=planned == 0,
    )


# ---------- scoring ----------


@dataclass(frozen=True)
class Score:
    brand: str
    questions_mentioning: int
    total_questions: int
    raw_mentions: int
    raw_answers: int
    stability: float | None


def score_brands(answers: Iterable[tuple[str, set[str]]], brands: list[str]) -> list[Score]:
    """Scores from (question_id, brands mentioned) pairs, one pair per answer.

    The last row covers all brands together, for the overall stability figure.
    """
    by_question: dict[str, list[set[str]]] = defaultdict(list)
    for question_id, mentioned in answers:
        by_question[question_id].append(mentioned)

    scores: list[Score] = []
    all_agreed = all_pairs = 0
    for brand in brands:
        hits = [(sum(brand in m for m in group), len(group)) for group in by_question.values()]
        pairs = [(n, size) for n, size in hits if n > 0 and size >= REPEATS]
        agreed = sum(n == size for n, size in pairs)
        all_agreed += agreed
        all_pairs += len(pairs)
        scores.append(
            Score(
                brand=brand,
                questions_mentioning=sum(n * 2 > size for n, size in hits),
                total_questions=len(hits),
                raw_mentions=sum(n for n, _ in hits),
                raw_answers=sum(size for _, size in hits),
                stability=agreed / len(pairs) if pairs else None,
            )
        )
    scores.append(
        Score(
            brand=ALL_BRANDS,
            questions_mentioning=sum(any(m for m in group) for group in by_question.values()),
            total_questions=len(by_question),
            raw_mentions=sum(bool(m) for group in by_question.values() for m in group),
            raw_answers=sum(len(group) for group in by_question.values()),
            stability=all_agreed / all_pairs if all_pairs else None,
        )
    )
    return scores


def score(db: Db, measurement_id: int, brands: list[str]) -> int:
    """Recompute share_of_voice for a trend measurement. Safe to repeat: rows are replaced, not added."""
    with db.connection() as conn, conn.transaction():
        measurement = one(
            conn.execute(
                "SELECT run_date, kind FROM sov_measurements WHERE id = %s", (measurement_id,)
            ).fetchone()
        )
        if measurement["kind"] != "trend":
            return 0
        rows = conn.execute(
            "SELECT a.model, a.grounded, a.question_id, "
            "       coalesce(array_agg(m.brand) FILTER (WHERE m.brand IS NOT NULL), '{}') AS brands "
            "FROM sov_answers a LEFT JOIN sov_mentions m ON m.answer_id = a.id "
            "WHERE a.measurement_id = %s GROUP BY a.id ORDER BY a.id",
            (measurement_id,),
        ).fetchall()
        by_model: dict[tuple[str, bool], list[tuple[str, set[str]]]] = defaultdict(list)
        for row in rows:
            by_model[(row["model"], row["grounded"])].append((row["question_id"], set(row["brands"])))

        conn.execute("DELETE FROM share_of_voice WHERE measurement_id = %s", (measurement_id,))
        saved = 0
        for (model, grounded), answers in by_model.items():
            for s in score_brands(answers, brands):
                conn.execute(
                    "INSERT INTO share_of_voice (run_date, model, brand, measurement_id, grounded, "
                    "answers_mentioning, total_questions, raw_mentions, raw_answers, stability) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        measurement["run_date"],
                        model,
                        s.brand,
                        measurement_id,
                        grounded,
                        s.questions_mentioning,
                        s.total_questions,
                        s.raw_mentions,
                        s.raw_answers,
                        s.stability,
                    ),
                )
                saved += 1
    return saved


def rescan(db: Db, detector: BrandDetector, brands: list[str]) -> int:
    """Re-detect brands in every stored answer, for when the detection rules improve. No model calls."""
    changed = 0
    with db.connection() as conn:
        answers = conn.execute("SELECT id, answer FROM sov_answers ORDER BY id").fetchall()
        measurements = [r["id"] for r in conn.execute("SELECT id FROM sov_measurements ORDER BY id")]
        for row in answers:
            new = {m.brand: m.matched for m in detector.find(row["answer"])}
            with conn.transaction():
                old = conn.execute(
                    "DELETE FROM sov_mentions WHERE answer_id = %s RETURNING brand", (row["id"],)
                ).fetchall()
                changed += {r["brand"] for r in old} != set(new)
                for brand, matched in new.items():
                    conn.execute(
                        "INSERT INTO sov_mentions (answer_id, brand, matched) VALUES (%s, %s, %s)",
                        (row["id"], brand, matched),
                    )
    for measurement_id in measurements:
        score(db, measurement_id, brands)
    return changed
