from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from geo import api
from geo.db import Db, make_pool
from geo.pipeline import steps
from geo.pipeline.runs import StepResult, start_run
from geo.settings import Settings, get_settings

ADMIN = {"Authorization": "Bearer right-token"}


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        admin_token=SecretStr("right-token"),
        gh_dispatch_token=SecretStr("gh-token"),
    )


@pytest.fixture
def client(db: Db, settings: Settings) -> Iterator[TestClient]:
    app = api.create_app(lambda: make_pool(db.conninfo))
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def filled(db: Db) -> None:
    with db.connection() as conn:
        conn.execute("INSERT INTO runs (trigger, status) VALUES ('cli', 'succeeded')")
        conn.execute(
            "INSERT INTO run_steps (run_id, step, status, counts) VALUES (1, 'collect', 'succeeded', '{\"n\": 2}')"
        )
        conn.execute("INSERT INTO videos (video_id, query) VALUES ('v', 'q'), ('w', 'q')")
        conn.execute(
            "INSERT INTO question_groups (question, topic, anchor, embed_model) VALUES ('Is it ok?', 'serum', '{1}', 'e')"
        )
        for cid, video in (("a", "v"), ("b", "w")):
            conn.execute(
                "INSERT INTO comments (comment_id, video_id, url, body, published_at) "
                "VALUES (%s, %s, 'https://youtu.be/' || %s, 'private words', now())",
                (cid, video, cid),
            )
            conn.execute(
                "INSERT INTO signals (comment_id, position, kind, question, topic, group_id) "
                "VALUES (%s, 1, 'question', 'Is it ok to use?', 'serum', 1)",
                (cid,),
            )
        conn.execute(
            "INSERT INTO opportunities (run_id, group_id, demand, relevance, ai_gap, score, suitable, reason) "
            "VALUES (1, 1, 1, 1, 1, 1, true, 'Fits.')"
        )
        conn.execute(
            "INSERT INTO drafts (group_id, format, inputs_hash, title, body_md, status, model) "
            "VALUES (1, 'faq', 'h', 'Title', 'Body', 'ready', 'm')"
        )
        conn.execute(
            "INSERT INTO sov_measurements (run_date, kind, question_set, status) VALUES ('2026-12-20', 'trend', 's', 'complete')"
        )
        conn.execute(
            "INSERT INTO sov_answers (measurement_id, series, model, grounded, question_id, question, repeat, answer) "
            "VALUES (1, 's', 'm', true, 'q01', 'Which?', 1, 'Plum shampoo')"
        )
        conn.execute("INSERT INTO sov_mentions VALUES (1, 'Plum', 'Plum')")
        conn.execute("INSERT INTO sov_citations VALUES (1, 'https://nykaa.com/x', 'nykaa.com', true)")
        conn.execute(
            "INSERT INTO share_of_voice VALUES ('2026-12-20', 'm', 'Plum', 1, true, 1, 1, 1, 1, NULL)"
        )


def test_every_read_route_works_on_an_empty_database(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok", "database": True}
    for path in (
        "/questions",
        "/opportunities",
        "/drafts",
        "/share-of-voice",
        "/share-of-voice/citations",
        "/runs",
    ):
        response = client.get(path)
        assert (response.status_code, response.json()) == (200, []), path


def test_reads_return_the_stored_data(client: TestClient, filled: None) -> None:
    [question] = client.get("/questions").json()
    assert (question["group_id"], question["mentions"], question["videos"]) == ("G-0001", 2, 2)
    detail = client.get("/questions/G-0001").json()
    assert detail["kinds"] == {"question": 2}
    assert detail["wordings"] == ["Is it ok to use?"]
    assert client.get("/opportunities").json()[0]["draft_id"] == 1
    assert client.get("/drafts/1").json()["body_md"] == "Body"
    share = client.get("/share-of-voice").json()[0]
    assert (share["brand"], share["low"], share["high"]) == ("Plum", 0.207, 1.0)
    assert client.get("/share-of-voice/other-brands").json() == []
    assert client.get("/share-of-voice/answers?question_id=q01").json()[0]["brands"] == ["Plum"]
    assert client.get("/share-of-voice/citations").json()[0]["domain"] == "nykaa.com"
    assert client.get("/runs").json()[0]["steps"][0]["counts"] == {"n": 2}


def test_filters(client: TestClient, filled: None) -> None:
    assert len(client.get("/questions?topic=serum").json()) == 1
    assert client.get("/questions?topic=oil").json() == []
    assert client.get("/questions?search=nothing").json() == []


def test_one_video_groups_and_medical_groups_are_kept_apart(db: Db, client: TestClient, filled: None) -> None:
    with db.connection() as conn:
        for question, videos in (("Does minoxidil work?", ("v", "w")), ("Which oil is this?", ("v", "v"))):
            gid = conn.execute(
                "INSERT INTO question_groups (question, topic, anchor, embed_model) "
                "VALUES (%s, 'other', '{1}', 'e') RETURNING id",
                (question,),
            ).fetchone()["id"]  # type: ignore[index]
            for n, video in enumerate(videos):
                cid = f"{gid}-{n}"
                conn.execute(
                    "INSERT INTO comments (comment_id, video_id, url, body, published_at) "
                    "VALUES (%s, %s, 'u', 'x', now())",
                    (cid, video),
                )
                conn.execute(
                    "INSERT INTO signals (comment_id, position, kind, question, topic, group_id) "
                    "VALUES (%s, 1, 'question', %s, 'other', %s)",
                    (cid, question, gid),
                )
    assert [q["question"] for q in client.get("/questions").json()] == ["Is it ok?"]
    [medical] = client.get("/questions?medical=true").json()
    assert (medical["question"], medical["medical"]) == ("Does minoxidil work?", True)


def test_comment_text_is_never_returned(client: TestClient, filled: None) -> None:
    for path in ("/questions", "/questions/G-0001", "/opportunities"):
        assert "private words" not in client.get(path).text


@pytest.mark.parametrize(
    ("path", "status"),
    [("/questions/G-9999", 404), ("/drafts/9", 404), ("/questions?limit=0", 422), ("/nothing", 404)],
)
def test_errors_have_one_shape(client: TestClient, path: str, status: int) -> None:
    response = client.get(path)
    assert response.status_code == status
    assert response.json()["error"]["status"] == status


@pytest.mark.parametrize("path", ["/runs", "/runs/steps/group"])
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}])
def test_starting_work_needs_the_admin_token(client: TestClient, path: str, headers: dict[str, str]) -> None:
    assert client.post(path, headers=headers).status_code == 401


def test_admin_routes_are_closed_when_no_token_is_configured(client: TestClient, settings: Settings) -> None:
    settings.admin_token = None
    assert client.post("/runs", headers={"Authorization": "Bearer "}).status_code == 503


def test_post_runs_starts_the_workflow(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: dict[str, Any] = {}

    def post(url: str, **kwargs: Any) -> httpx.Response:
        sent.update(url=url, **kwargs)
        return httpx.Response(204)

    monkeypatch.setattr(api.httpx, "post", post)
    assert client.post("/runs", headers=ADMIN).status_code == 202
    assert sent["url"].endswith("/actions/workflows/weekly.yml/dispatches")
    assert sent["json"] == {"ref": "main", "inputs": {"trigger": "api"}}

    monkeypatch.setattr(api.httpx, "post", lambda *_, **__: httpx.Response(403))
    response = client.post("/runs", headers=ADMIN)
    assert response.status_code == 502
    assert "gh-token" not in response.text


def test_one_step_runs_in_the_background(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(steps.STEPS, "group", lambda _: StepResult(counts={"n": 1}))
    started = client.post("/runs/steps/group", headers=ADMIN)
    assert started.status_code == 202
    for _ in range(50):
        [run] = client.get("/runs").json()
        if run["status"] != "running":
            break
        time.sleep(0.05)
    assert (run["id"], run["status"], run["trigger"]) == (started.json()["run_id"], "succeeded", "api")
    assert client.post("/runs/steps/unknown", headers=ADMIN).status_code == 404


def test_step_is_refused_while_another_run_is_active(client: TestClient, db: Db) -> None:
    start_run(db, "cli")
    assert client.post("/runs/steps/group", headers=ADMIN).status_code == 409


def test_a_run_that_stopped_reporting_is_shown_as_failed(client: TestClient, db: Db) -> None:
    with db.connection() as conn:  # as if GitHub cancelled the job an hour ago
        run = conn.execute(
            "INSERT INTO runs (trigger, status, heartbeat_at) VALUES ('schedule', 'running', now() - interval '1 hour') "
            "RETURNING id"
        ).fetchone()
        assert run is not None
        conn.execute(
            "INSERT INTO run_steps (run_id, step, status) VALUES (%s, 'collect', 'running')", (run["id"],)
        )
    [cancelled] = client.get("/runs").json()
    assert (cancelled["status"], cancelled["steps"][0]["status"]) == ("failed", "failed")
    start_run(db, "cli")  # one that has just reported stays running
    assert client.get("/runs").json()[0]["status"] == "running"
