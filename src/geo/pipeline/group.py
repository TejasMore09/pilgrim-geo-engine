"""Step 3: put each question into a permanent group.

Code first rules out groups about another brand, ingredient, product type or situation (specifics.py). Then
the question is compared with each remaining group's anchor (one fixed embedding per group):
- very similar: joins the group
- borderline: an LLM decides whether one article could answer both
- otherwise: starts a new group

Similarity alone isn't enough: "best shampoo for hair fall" and "best hair oil for hair fall" score 0.95,
higher than some true matches (see evals/question_pairs.yaml).

When a group reaches three mentions it gets its permanent title: the real wording closest to all the others.
If that title asks the same as an already titled group, the new group joins it instead. Titled groups are
never renamed, merged or renumbered, so their ids mean the same thing every week.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ValidationError

from geo.db import Db
from geo.llm import ApiError, Gemini
from geo.pipeline.runs import RunContext, StepResult, one
from geo.pipeline.specifics import Specifics, SpecificsFinder, could_match

log = logging.getLogger(__name__)

SAME = 0.965  # chosen on evals/question_pairs.yaml
MAYBE = 0.90
CANDIDATES = 5
MAX_ROUNDS = 6
JUDGE_BATCH = 40
TITLE_FROM = 3  # mentions before a group gets its permanent title

Vectors = NDArray[np.float32]


class Decision(BaseModel):
    item: int
    difference: str  # written first, so the model compares before it decides
    match: int


class Decisions(BaseModel):
    decisions: list[Decision]


JUDGE_PROMPT = """You sort shopper questions about hair fall into groups.
For each item you get a new question and numbered existing questions. Decide which existing question is asking
the same thing: one short article would fully answer both.

Not the same: a different ingredient (rosemary oil / onion oil), a different product type (shampoo / serum),
a different concern (hair fall / dandruff), a named cause or situation on one side only (hard water, pregnancy,
dandruff, thyroid, a brand), or a different kind of question (does it work / how to use it /
side effects / how long it takes).
The same: different wording, or a small detail that doesn't change the answer. How bad it is (heavy, severe,
continuous), who is asking (men, women, teenagers) and "hair fall" / "hair loss" / "shedding" don't make a new
question on their own.

Return one decision per item. `difference`: in a few words, what differs between the new question and the closest
existing one. `match`: the number of the existing question, or 0 if none is the same."""


@dataclass
class _Groups:
    """Existing groups in memory, in id order. Grows as new groups are created."""

    finder: SpecificsFinder
    ids: list[int] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    anchors: list[Vectors] = field(default_factory=list)
    specifics: list[Specifics] = field(default_factory=list)

    def add(self, group_id: int, question: str, anchor: Vectors) -> None:
        self.ids.append(group_id)
        self.questions.append(question)
        self.anchors.append(anchor)
        self.specifics.append(self.finder.find(question))

    def nearest(self, question: str, vector: Vectors, exclude: set[int]) -> list[tuple[int, float]]:
        """(position, similarity) of the closest groups about the same specific thing, best first."""
        if not self.ids:
            return []
        about = self.finder.find(question)
        scores = np.stack(self.anchors) @ vector
        # Stable sort: ties go to the older group, so the result doesn't depend on chance.
        order = np.argsort(-scores, kind="stable")
        found: list[tuple[int, float]] = []
        for i in map(int, order):
            if scores[i] < MAYBE or len(found) == CANDIDATES:
                break
            if i not in exclude and could_match(about, self.specifics[i]):
                found.append((i, float(scores[i])))
        return found


@dataclass
class _Pending:
    question: str
    topic: str
    signal_ids: list[int]
    vector: Vectors
    rejected: set[int] = field(default_factory=set)


def unit(vectors: list[list[float]]) -> Vectors:
    array = np.asarray(vectors, dtype=np.float32)
    return np.asarray(array / np.linalg.norm(array, axis=1, keepdims=True), dtype=np.float32)


def group(ctx: RunContext, gemini: Gemini, model: str, embed_model: str) -> StepResult:
    result = StepResult(counts={"signals_grouped": 0, "groups_new": 0, "judged": 0, "groups_titled": 0})
    groups = _load_groups(ctx.db, embed_model)
    pending = _load_pending(ctx.db, gemini, embed_model)
    log.info("%d distinct new questions, %d existing groups", len(pending), len(groups.ids))

    for round_number in range(1, MAX_ROUNDS + 1):
        if not pending:
            break
        last_round = round_number == MAX_ROUNDS
        borderline: list[tuple[_Pending, list[tuple[int, float]]]] = []
        for item in pending:
            near = groups.nearest(item.question, item.vector, item.rejected)
            if near and near[0][1] >= SAME:
                _join(ctx, groups, item, near[0], "similar", result)
            elif near and not last_round:
                borderline.append((item, near))
            else:
                _create(ctx, groups, item, embed_model, result)
        pending = _judge_all(ctx, gemini, model, groups, borderline, result)
        ctx.beat()
        log.info("round %d: %d still to place, %d groups", round_number, len(pending), len(groups.ids))

    _title_groups(ctx, gemini, model, embed_model, result)
    return result


# ---------- loading ----------


def _load_groups(db: Db, embed_model: str, titled_only: bool = False) -> _Groups:
    with db.connection() as conn:
        names = conn.execute(
            "SELECT DISTINCT unnest(brands || ingredients) AS name FROM signals ORDER BY name"
        ).fetchall()
        rows = conn.execute(
            "SELECT id, question, anchor, embed_model FROM question_groups WHERE titled OR NOT %s ORDER BY id",
            (titled_only,),
        ).fetchall()
    groups = _Groups(SpecificsFinder(n["name"] for n in names))
    for row in rows:
        if row["embed_model"] != embed_model:
            raise ValueError("Embedding model changed: old and new groups can't be compared. Re-embed first.")
        groups.add(row["id"], row["question"], np.asarray(row["anchor"], dtype=np.float32))
    return groups


def _load_pending(db: Db, gemini: Gemini, embed_model: str) -> list[_Pending]:
    """Ungrouped questions, oldest first. Identical wording is handled once."""
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT s.id, s.question, s.topic FROM signals s JOIN comments c USING (comment_id) "
            "WHERE s.group_id IS NULL AND c.available ORDER BY c.published_at, s.id"
        ).fetchall()
    ids: dict[str, list[int]] = {}
    first: dict[str, tuple[str, str]] = {}
    for row in rows:
        key = row["question"].lower().rstrip("?").strip()
        ids.setdefault(key, []).append(row["id"])
        first.setdefault(key, (row["question"], row["topic"]))
    if not ids:
        return []
    vectors = unit(gemini.embed(embed_model, [first[k][0] for k in ids]))
    return [_Pending(*first[k], ids[k], vectors[i]) for i, k in enumerate(ids)]


# ---------- placing ----------


def _join(
    ctx: RunContext, groups: _Groups, item: _Pending, near: tuple[int, float], method: str, result: StepResult
) -> None:
    position, similarity = near
    with ctx.db.connection() as conn:
        conn.execute(
            "UPDATE signals SET group_id = %s, match_method = %s, match_score = %s WHERE id = ANY(%s)",
            (groups.ids[position], method, similarity, item.signal_ids),
        )
    result.counts["signals_grouped"] = int(result.counts["signals_grouped"]) + len(item.signal_ids)


def _create(ctx: RunContext, groups: _Groups, item: _Pending, embed_model: str, result: StepResult) -> None:
    with ctx.db.connection() as conn, conn.transaction():
        row = conn.execute(
            "INSERT INTO question_groups (question, topic, anchor, embed_model, first_run_id) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (item.question, item.topic, item.vector.tolist(), embed_model, ctx.run_id),
        ).fetchone()
        group_id = int(one(row)["id"])
        conn.execute(
            "UPDATE signals SET group_id = %s, match_method = 'new', match_score = 1 WHERE id = ANY(%s)",
            (group_id, item.signal_ids),
        )
    groups.add(group_id, item.question, item.vector)
    result.counts["groups_new"] = int(result.counts["groups_new"]) + 1
    result.counts["signals_grouped"] = int(result.counts["signals_grouped"]) + len(item.signal_ids)


def _judge_all(
    ctx: RunContext,
    gemini: Gemini,
    model: str,
    groups: _Groups,
    borderline: list[tuple[_Pending, list[tuple[int, float]]]],
    result: StepResult,
) -> list[_Pending]:
    """Join the items the judge matched. Returns the rest, to be compared with newer groups next round."""
    rest: list[_Pending] = []
    for start in range(0, len(borderline), JUDGE_BATCH):
        batch = borderline[start : start + JUDGE_BATCH]
        try:
            matches = judge(
                gemini,
                model,
                [(item.question, [groups.questions[i] for i, _ in near]) for item, near in batch],
            )
        except (ApiError, ValidationError) as exc:
            # Left ungrouped on purpose: the next run tries again instead of guessing.
            result.errors.append(
                f"{len(batch)} questions not grouped: {type(exc).__name__}: {str(exc)[:200]}"
            )
            continue
        result.counts["judged"] = int(result.counts["judged"]) + len(batch)
        for (item, near), match in zip(batch, matches, strict=True):
            if match is None:
                item.rejected.update(i for i, _ in near)
                rest.append(item)
            else:
                _join(ctx, groups, item, near[match], "judged", result)
        ctx.beat()
    return rest


def judge(gemini: Gemini, model: str, items: list[tuple[str, list[str]]]) -> list[int | None]:
    """For each (question, candidates): the position of the candidate asking the same thing, or None."""
    prompt = "\n\n".join(
        f"Item {n}\nNew: {question}\n" + "\n".join(f"{k}. {c}" for k, c in enumerate(candidates, start=1))
        for n, (question, candidates) in enumerate(items, start=1)
    )
    reply = gemini.generate_model(model, prompt, Decisions, system=JUDGE_PROMPT)
    chosen = {d.item: d.match for d in reply.decisions}
    return [
        m - 1 if 1 <= (m := chosen.get(n, 0)) <= len(candidates) else None
        for n, (_, candidates) in enumerate(items, start=1)
    ]


# ---------- titles ----------


def _title_groups(ctx: RunContext, gemini: Gemini, model: str, embed_model: str, result: StepResult) -> None:
    with ctx.db.connection() as conn:
        rows = conn.execute(
            "SELECT id, array_agg(question ORDER BY question) AS wordings, "
            "       array_agg(times ORDER BY question) AS times "
            "FROM (SELECT g.id, s.question, count(*) AS times FROM question_groups g "
            "      JOIN signals s ON s.group_id = g.id WHERE NOT g.titled GROUP BY g.id, s.question) AS w "
            "GROUP BY id HAVING sum(times) >= %s ORDER BY sum(times) DESC, id",
            (TITLE_FROM,),
        ).fetchall()
    if not rows:
        return
    vectors = unit(gemini.embed(embed_model, [w for row in rows for w in row["wordings"]]))
    titled = _load_groups(ctx.db, embed_model, titled_only=True)
    moved: dict[int, int] = {}
    borderline: list[tuple[int, str, list[int]]] = []
    start = 0
    for row in rows:
        group_id, wordings = row["id"], row["wordings"]
        own = vectors[start : start + len(wordings)]
        start += len(wordings)
        # The wording most similar to all mentions, counting each mention once.
        centre = int(np.argmax(own @ own.T @ np.asarray(row["times"], dtype=np.float32)))
        title, anchor = wordings[centre], own[centre]
        near = titled.nearest(title, anchor, set())
        if near and near[0][1] >= SAME:
            moved[group_id] = titled.ids[near[0][0]]
            continue
        if near:
            borderline.append((group_id, title, [i for i, _ in near]))
        with ctx.db.connection() as conn:
            conn.execute(
                "UPDATE question_groups SET question = %s, anchor = %s WHERE id = %s",
                (title, anchor.tolist(), group_id),
            )
        titled.add(group_id, title, anchor)

    unsure: set[int] = set()
    for i in range(0, len(borderline), JUDGE_BATCH):
        batch = borderline[i : i + JUDGE_BATCH]
        try:
            matches = judge(
                gemini, model, [(t, [titled.questions[k] for k in options]) for _, t, options in batch]
            )
        except (ApiError, ValidationError) as exc:
            result.errors.append(f"{len(batch)} groups not titled: {type(exc).__name__}: {str(exc)[:200]}")
            unsure.update(group_id for group_id, _, _ in batch)
            continue
        for (group_id, _, options), match in zip(batch, matches, strict=True):
            if match is not None:
                moved[group_id] = titled.ids[options[match]]

    with ctx.db.connection() as conn, conn.transaction():
        for group_id in moved:
            target = moved[group_id]
            while target in moved:  # always points at an earlier group, so this ends
                target = moved[target]
            conn.execute("UPDATE signals SET group_id = %s WHERE group_id = %s", (target, group_id))
        done = [row["id"] for row in rows if row["id"] not in moved and row["id"] not in unsure]
        conn.execute("UPDATE question_groups SET titled = true WHERE id = ANY(%s)", (done,))
    result.counts["groups_titled"] = len(done)
    result.counts["groups_joined"] = len(moved)
