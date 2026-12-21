"""The HTTP API behind the dashboard.

Reading is public, because everything shown is already public or aggregated. Starting work needs
ADMIN_TOKEN. Routes stay thin: the pipeline lives in geo.pipeline and is shared with the CLI and the
weekly workflow. Comment text is never returned, only our own question wording and a link to the source.
"""

from __future__ import annotations

import hmac
import logging
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import date, datetime
from typing import Annotated, Any, Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from geo import config
from geo.brands import untracked_brands
from geo.db import Db, make_pool, migrate, ping
from geo.pipeline import steps
from geo.pipeline.drafts import checked_drafts
from geo.pipeline.opportunities import checked_reason
from geo.pipeline.ranking import RankedGroup, group_label, ranked_groups
from geo.pipeline.runs import RunActiveError, RunContext, close_stale_runs, run_steps, start_run
from geo.pipeline.share_of_voice import ALL_BRANDS
from geo.pipeline.sov_stats import OtherBrand, count_other_brands, wilson
from geo.pipeline.structured import json_ld
from geo.settings import Settings, get_settings

log = logging.getLogger(__name__)

WORKFLOW_FILE = "weekly.yml"


# ---------- responses ----------


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    database: bool


class Question(BaseModel):
    group_id: str
    question: str
    topic: str
    mentions: int
    videos: int
    latest: datetime
    score: float
    medical: bool
    example_urls: list[str]


class WeekCount(BaseModel):
    week: date
    mentions: int


class QuestionDetail(Question):
    kinds: dict[str, int]
    by_week: list[WeekCount]
    wordings: list[str]
    urls: list[str]


class Opportunity(BaseModel):
    group_id: str
    question: str
    topic: str
    score: float
    demand: float
    relevance: float
    ai_gap: float
    suitable: bool
    reason: str
    best_format: str
    product_ids: list[str]
    page_question: str | None = None  # the brand-free question the page answers
    draft_id: int | None


class DraftSummary(BaseModel):
    id: int
    group_id: str
    question: str
    format: str
    title: str
    status: str
    created_at: datetime
    problems: list[
        str
    ] = []  # what today's checks find; a draft with problems is held back as "needs rewrite"


class Draft(DraftSummary):
    body_md: str
    model: str
    checks: dict[str, Any]
    json_ld: dict[str, Any]  # schema.org FAQPage or Article, for the page's <head>


class BrandShare(BaseModel):
    run_date: date
    model: str
    grounded: bool
    brand: str
    answers_mentioning: int
    total_questions: int
    raw_mentions: int
    raw_answers: int
    stability: float | None
    low: float  # 95% Wilson interval of answers_mentioning / total_questions
    high: float


class BuyerAnswer(BaseModel):
    question_id: str
    question: str
    model: str
    grounded: bool
    repeat: int
    answer: str
    brands: list[str]


class CitedSite(BaseModel):
    run_date: date
    model: str
    domain: str
    answers_citing: int


class StepRecord(BaseModel):
    step: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    counts: dict[str, Any]
    errors: list[str]


class Run(BaseModel):
    id: int
    trigger: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    workflow_url: str | None
    steps: list[StepRecord]


class Started(BaseModel):
    message: str
    run_id: int | None = None


# ---------- app ----------


def get_db(request: Request) -> Db:
    db: Db = request.app.state.db
    return db


Database = Annotated[Db, Depends(get_db)]
Config = Annotated[Settings, Depends(get_settings)]


def require_admin(
    settings: Config,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
) -> None:
    if settings.admin_token is None:
        raise HTTPException(503, "ADMIN_TOKEN is not set on the server")
    given = credentials.credentials.encode() if credentials else b""
    if not hmac.compare_digest(given, settings.admin_token.get_secret_value().encode()):
        raise HTTPException(401, "A valid admin token is required", {"WWW-Authenticate": "Bearer"})


Admin = Depends(require_admin)


def create_app(open_db: Callable[[], Db] | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db = open_db() if open_db else make_pool(get_settings().require("database_url"))
        with db:
            migrate(db)
            app.state.db = db
            yield

    app = FastAPI(
        title="Pilgrim GEO engine",
        description="What shoppers ask about hair fall, what to write next, and how often AI answers mention Pilgrim.",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip().rstrip("/") for o in get_settings().web_origin.split(",")],
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(Exception, _unexpected_error)
    _add_routes(app)
    return app


def _error(status: int, message: str, headers: Any = None) -> JSONResponse:
    return JSONResponse({"error": {"status": status, "message": message}}, status, headers)


async def _http_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    return _error(exc.status_code, str(exc.detail), exc.headers)


async def _validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    first = exc.errors()[0]
    where = ".".join(str(part) for part in first["loc"][1:])
    return _error(422, f"{where}: {first['msg']}" if where else first["msg"])


async def _unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    log.error("%s %s failed", request.method, request.url.path, exc_info=exc)
    return _error(500, "Something went wrong on the server")


def _add_routes(app: FastAPI) -> None:
    @app.get("/health", tags=["system"])
    def health(db: Database) -> Health:
        try:
            ping(db)
        except Exception:
            log.exception("database check failed")
            return Health(status="degraded", database=False)
        return Health(status="ok", database=True)

    # ---------- questions ----------

    @app.get("/questions", tags=["questions"])
    def questions(
        db: Database,
        limit: Annotated[int, Query(ge=1, le=200)] = 30,
        topic: str | None = None,
        search: Annotated[str | None, Query(max_length=100)] = None,
        medical: bool = False,
    ) -> list[Question]:
        """Question groups asked under at least two videos, ranked by how often and how recently people ask.

        Medical questions (medicines, conditions) are listed only with `medical=true`: they aren't for content.
        """
        groups = ranked_groups(db, recurring=True, medical=medical)
        if topic:
            groups = [g for g in groups if g.topic == topic]
        if search:
            groups = [g for g in groups if search.lower() in g.question.lower()]
        return [_question(g) for g in groups[:limit]]

    @app.get("/questions/{group_id}", tags=["questions"])
    def question(group_id: str, db: Database) -> QuestionDetail:
        found = next((g for g in ranked_groups(db) if g.label == group_id.upper()), None)
        if found is None:
            raise HTTPException(404, f"No question group {group_id}")
        with db.connection() as conn:
            rows = conn.execute(
                "SELECT DISTINCT ON (c.comment_id) s.kind, s.question, c.url, c.published_at "
                "FROM signals s JOIN comments c USING (comment_id) "
                "WHERE s.group_id = %s AND c.available ORDER BY c.comment_id, s.position",
                (found.id,),
            ).fetchall()
            weeks = conn.execute(
                "SELECT date_trunc('week', c.published_at)::date AS week, count(DISTINCT c.comment_id) AS mentions "
                "FROM signals s JOIN comments c USING (comment_id) "
                "WHERE s.group_id = %s AND c.available AND c.published_at > now() - interval '1 year' "
                "GROUP BY 1 ORDER BY 1",
                (found.id,),
            ).fetchall()
        rows.sort(key=lambda r: r["published_at"], reverse=True)
        kinds: dict[str, int] = {}
        for row in rows:
            kinds[row["kind"]] = kinds.get(row["kind"], 0) + 1
        return QuestionDetail(
            **_question(found).model_dump(),
            kinds=kinds,
            by_week=[WeekCount(**w) for w in weeks],
            wordings=list(dict.fromkeys(r["question"] for r in rows))[:12],
            urls=[r["url"] for r in rows[:50]],
        )

    # ---------- content ----------

    @app.get("/opportunities", tags=["content"])
    def opportunities(db: Database) -> list[Opportunity]:
        """The latest scoring of which questions Pilgrim should answer, best first."""
        with db.connection() as conn:
            rows = conn.execute(
                "SELECT o.*, g.question, g.topic, "
                "  (SELECT d.id FROM drafts d WHERE d.group_id = g.id AND d.status = 'ready' "
                "   ORDER BY d.chosen_run_id DESC NULLS LAST, d.id DESC LIMIT 1) AS draft_id "
                "FROM opportunities o JOIN question_groups g ON g.id = o.group_id "
                "WHERE o.run_id = (SELECT max(run_id) FROM opportunities) "
                "ORDER BY o.suitable DESC, o.score DESC, o.group_id"
            ).fetchall()
        products = config.load_products().approved
        # Checked again here too, so reasons saved before the check existed are covered.
        return [
            Opportunity(
                **{
                    **r,
                    "group_id": group_label(r["group_id"]),
                    "reason": checked_reason(r["reason"], r["question"], products),
                }
            )
            for r in rows
        ]

    @app.get("/drafts", tags=["content"])
    def drafts(db: Database) -> list[DraftSummary]:
        """This week's drafts. One with `problems` fails today's checks and is held back from output/content/."""
        rules = steps.draft_rules()
        return [
            DraftSummary(**{**r, "group_id": group_label(r["group_id"])}) for r in checked_drafts(db, rules)
        ]

    @app.get("/drafts/{draft_id}", tags=["content"])
    def draft(draft_id: int, db: Database) -> Draft:
        with db.connection() as conn:
            row = conn.execute(
                "SELECT d.*, coalesce(d.question, g.question) AS question "
                "FROM drafts d JOIN question_groups g ON g.id = d.group_id WHERE d.id = %s",
                (draft_id,),
            ).fetchone()
        if row is None:
            raise HTTPException(404, f"No draft {draft_id}")
        schema = json_ld(row["format"], row["title"], row["question"], row["body_md"])
        problems = steps.draft_rules().problems(row) if row["status"] == "ready" else []
        return Draft(
            **{**row, "group_id": group_label(row["group_id"]), "json_ld": schema, "problems": problems}
        )

    # ---------- share of voice ----------

    @app.get("/share-of-voice", tags=["share of voice"])
    def share_of_voice(db: Database) -> list[BrandShare]:
        """Every complete weekly measurement. The web-search sample is marked `grounded`."""
        with db.connection() as conn:
            rows = conn.execute(
                "SELECT s.* FROM share_of_voice s JOIN sov_measurements m ON m.id = s.measurement_id "
                "WHERE m.status = 'complete' ORDER BY s.run_date, s.grounded, s.model, s.brand = %s, s.brand",
                (ALL_BRANDS,),
            ).fetchall()
        shares = []
        for r in rows:
            low, high = wilson(r["answers_mentioning"], r["total_questions"])
            shares.append(BrandShare(**r, low=round(low, 3), high=round(high, 3)))
        return shares

    @app.get("/share-of-voice/other-brands", tags=["share of voice"])
    def other_brand_counts(db: Database) -> list[OtherBrand]:
        """Untracked brands the AI answers name (config/brands.yaml, other_brands), per measurement and model."""
        return count_other_brands(db, untracked_brands(config.load_brands()))

    @app.get("/share-of-voice/answers", tags=["share of voice"])
    def answers(
        db: Database,
        question_id: Annotated[str, Query(pattern=r"^q\d{2}$")],
        run_date: date | None = None,
    ) -> list[BuyerAnswer]:
        """The stored AI answers behind the numbers, so anyone can check the counting."""
        with db.connection() as conn:
            rows = conn.execute(
                "SELECT a.question_id, a.question, a.model, a.grounded, a.repeat, a.answer, "
                "  coalesce(array_agg(m.brand ORDER BY m.brand) FILTER (WHERE m.brand IS NOT NULL), '{}') AS brands "
                "FROM sov_answers a LEFT JOIN sov_mentions m ON m.answer_id = a.id "
                "WHERE a.question_id = %(q)s AND a.measurement_id = ("
                "  SELECT id FROM sov_measurements WHERE kind = 'trend' "
                "  AND (%(day)s::date IS NULL OR run_date = %(day)s::date) ORDER BY run_date DESC LIMIT 1) "
                "GROUP BY a.id ORDER BY a.grounded, a.model, a.repeat",
                {"q": question_id, "day": run_date},
            ).fetchall()
        return [BuyerAnswer(**r) for r in rows]

    @app.get("/share-of-voice/citations", tags=["share of voice"])
    def citations(db: Database, limit: Annotated[int, Query(ge=1, le=100)] = 25) -> list[CitedSite]:
        """Sites cited in the latest web-search sample."""
        with db.connection() as conn:
            rows = conn.execute(
                "WITH latest AS (SELECT m.id, m.run_date FROM sov_measurements m WHERE m.kind = 'trend' "
                "  AND EXISTS (SELECT 1 FROM sov_answers a WHERE a.measurement_id = m.id AND a.grounded) "
                "  ORDER BY m.run_date DESC LIMIT 1) "
                "SELECT latest.run_date, a.model, c.domain, count(DISTINCT a.id) AS answers_citing "
                "FROM latest JOIN sov_answers a ON a.measurement_id = latest.id "
                "JOIN sov_citations c ON c.answer_id = a.id WHERE c.cited "
                "GROUP BY latest.run_date, a.model, c.domain ORDER BY answers_citing DESC, c.domain LIMIT %s",
                (limit,),
            ).fetchall()
        return [CitedSite(**r) for r in rows]

    # ---------- runs ----------

    @app.get("/runs", tags=["runs"])
    def runs(db: Database, limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[Run]:
        with db.connection() as conn:
            close_stale_runs(conn)
            found = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT %s", (limit,)).fetchall()
            step_rows = conn.execute(
                "SELECT * FROM run_steps WHERE run_id = ANY(%s) ORDER BY started_at",
                ([r["id"] for r in found],),
            ).fetchall()
        by_run: dict[int, list[StepRecord]] = {}
        for row in step_rows:
            by_run.setdefault(row["run_id"], []).append(StepRecord(**row))
        return [Run(**r, steps=by_run.get(r["id"], [])) for r in found]

    @app.post("/runs", status_code=202, dependencies=[Admin], tags=["runs"])
    def start_weekly_run(settings: Config) -> Started:
        """Start the full pipeline as a GitHub workflow, where it has time to finish."""
        _dispatch_workflow(settings)
        return Started(message="The workflow was started on GitHub. It appears under runs in about a minute.")

    @app.post("/runs/steps/{step}", status_code=202, dependencies=[Admin], tags=["runs"])
    def run_step(step: str, db: Database) -> Started:
        """Run one step on this server, in the background. Follow it with GET /runs."""
        if step not in steps.STEPS:
            raise HTTPException(404, f"Unknown step. Steps: {', '.join(steps.STEPS)}")
        try:
            ctx = start_run(db, "api")
        except RunActiveError as exc:
            raise HTTPException(409, str(exc)) from exc
        threading.Thread(target=_run_in_background, args=(ctx, step), daemon=True).start()
        return Started(message=f"Step {step} started", run_id=ctx.run_id)


def _question(g: RankedGroup) -> Question:
    return Question(
        group_id=g.label,
        question=g.question,
        topic=g.topic,
        mentions=g.mentions,
        videos=g.videos,
        latest=g.latest,
        score=round(g.weight, 2),
        medical=g.medical,
        example_urls=g.example_urls,
    )


def _run_in_background(ctx: RunContext, step: str) -> None:
    try:
        run_steps(ctx, {step: steps.STEPS[step]})
    except Exception:
        log.exception("run %d failed", ctx.run_id)


def _dispatch_workflow(settings: Settings) -> None:
    if settings.gh_dispatch_token is None:
        raise HTTPException(503, "GH_DISPATCH_TOKEN is not set on the server")
    url = f"https://api.github.com/repos/{settings.github_repo}/actions/workflows/{WORKFLOW_FILE}/dispatches"
    try:
        response = httpx.post(
            url,
            headers={
                "Authorization": f"Bearer {settings.gh_dispatch_token.get_secret_value()}",
                "Accept": "application/vnd.github+json",
            },
            json={"ref": "main", "inputs": {"trigger": "api"}},
            timeout=20,
        )
    except httpx.TransportError as exc:
        raise HTTPException(502, "GitHub could not be reached") from exc
    if not response.is_success:
        log.error("workflow dispatch failed with HTTP %d", response.status_code)
        raise HTTPException(502, f"GitHub refused to start the workflow (HTTP {response.status_code})")


app = create_app()
