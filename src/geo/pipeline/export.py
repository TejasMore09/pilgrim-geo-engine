"""Last step: write the files in output/. Built from the database each time, so rerunning can't duplicate rows."""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Iterable
from pathlib import Path

import yaml

from geo.brands import BrandDetector
from geo.db import Db
from geo.pipeline.drafts import DraftRules, checked_drafts
from geo.pipeline.ranking import TOP_GROUPS, RankedGroup, content_groups, group_label, ranked_groups
from geo.pipeline.runs import RunContext, StepResult
from geo.pipeline.share_of_voice import ALL_BRANDS
from geo.pipeline.sov_stats import count_other_brands, wilson
from geo.pipeline.structured import json_ld


def export(ctx: RunContext, folder: Path, rules: DraftRules, untracked: BrandDetector) -> StepResult:
    folder.mkdir(parents=True, exist_ok=True)
    written, held_back = write_content(ctx.db, folder / "content", rules)
    return StepResult(
        counts={
            "question_groups": write_questions(content_groups(ctx.db), folder / "questions.csv"),
            "medical_groups": write_questions(
                ranked_groups(ctx.db, TOP_GROUPS, recurring=True, medical=True),
                folder / "questions_medical.csv",
            ),
            "share_of_voice_rows": write_share_of_voice(ctx.db, folder / "share_of_voice.csv"),
            "stability_rows": write_stability(ctx.db, folder / "share_of_voice_stability.csv"),
            "interval_rows": write_intervals(ctx.db, folder / "share_of_voice_intervals.csv"),
            "other_brand_rows": write_other_brands(ctx.db, untracked, folder / "other_brands.csv"),
            "citation_rows": write_citations(ctx.db, folder / "citations.csv"),
            "drafts": written,
            "drafts_held_back": held_back,
        }
    )


def _write_csv(path: Path, header: list[str], rows: Iterable[Iterable[object]]) -> int:
    lines = [list(row) for row in rows]
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(lines)
    return len(lines)


def write_questions(groups: list[RankedGroup], path: Path) -> int:
    return _write_csv(
        path,
        ["group_id", "question", "mentions", "latest_date", "example_urls"],
        (
            (g.label, g.question, g.mentions, g.latest.date().isoformat(), " | ".join(g.example_urls))
            for g in groups
        ),
    )


def write_share_of_voice(db: Db, path: Path) -> int:
    """The trend only: complete measurements of the ungrounded models."""
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT s.run_date, s.model, s.brand, s.answers_mentioning, s.total_questions "
            "FROM share_of_voice s JOIN sov_measurements m ON m.id = s.measurement_id "
            "WHERE m.status = 'complete' AND NOT s.grounded AND s.brand <> %s "
            "ORDER BY s.run_date, s.model, s.answers_mentioning DESC, s.brand",
            (ALL_BRANDS,),
        ).fetchall()
    header = ["run_date", "model", "brand", "answers_mentioning", "total_questions"]
    return _write_csv(path, header, (r.values() for r in rows))


def write_intervals(db: Db, path: Path) -> int:
    """The trend numbers with a 95% Wilson interval: a change inside the range is too small to call."""
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT s.run_date, s.model, s.brand, s.answers_mentioning, s.total_questions "
            "FROM share_of_voice s JOIN sov_measurements m ON m.id = s.measurement_id "
            "WHERE m.status = 'complete' AND NOT s.grounded AND s.brand <> %s "
            "ORDER BY s.run_date, s.model, s.answers_mentioning DESC, s.brand",
            (ALL_BRANDS,),
        ).fetchall()
    header = ["run_date", "model", "brand", "answers_mentioning", "total_questions", "low_95", "high_95"]
    return _write_csv(
        path,
        header,
        (
            [*r.values(), *(f"{x:.3f}" for x in wilson(r["answers_mentioning"], r["total_questions"]))]
            for r in rows
        ),
    )


def write_other_brands(db: Db, detector: BrandDetector, path: Path) -> int:
    """Untracked brands named in the stored answers."""
    header = ["run_date", "model", "brand", "answers_naming", "total_answers", "questions_naming"]
    rows = count_other_brands(db, detector)
    return _write_csv(
        path,
        header,
        ((r.run_date, r.model, r.brand, r.answers_naming, r.total_answers, r.questions_naming) for r in rows),
    )


def write_stability(db: Db, path: Path) -> int:
    """How much the three repeats agreed, next to the raw counts behind the headline number."""
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT s.run_date, s.model, s.brand, round(s.stability::numeric, 2) AS stability, "
            "       s.raw_mentions, s.raw_answers "
            "FROM share_of_voice s JOIN sov_measurements m ON m.id = s.measurement_id "
            "WHERE m.status = 'complete' AND NOT s.grounded "
            "ORDER BY s.run_date, s.model, s.brand = %s, s.brand",
            (ALL_BRANDS,),
        ).fetchall()
    header = ["run_date", "model", "brand", "stability", "raw_mentions", "raw_answers"]
    return _write_csv(path, header, (r.values() for r in rows))


def write_citations(db: Db, path: Path) -> int:
    """Sites the web-search model cited, from the separate one-answer-per-question sample."""
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT m.run_date, a.model, c.domain, count(DISTINCT a.id) AS answers_citing, "
            "       (SELECT count(*) FROM sov_answers x "
            "        WHERE x.measurement_id = m.id AND x.model = a.model) AS total_answers "
            "FROM sov_citations c JOIN sov_answers a ON a.id = c.answer_id "
            "JOIN sov_measurements m ON m.id = a.measurement_id "
            "WHERE c.cited AND m.kind = 'trend' GROUP BY m.id, a.model, c.domain "
            "ORDER BY m.run_date, a.model, answers_citing DESC, c.domain"
        ).fetchall()
    header = ["run_date", "model", "domain", "answers_citing", "total_answers"]
    return _write_csv(path, header, (r.values() for r in rows))


def write_content(db: Db, folder: Path, rules: DraftRules) -> tuple[int, int]:
    """The chosen drafts that pass today's checks, with links to where the question was asked.

    Returns (written, held back). A draft that fails a check added since it was written is held back until it's
    rewritten: the dashboard shows it as needing a rewrite, with the reason.
    """
    drafts = checked_drafts(db, rules)
    if not drafts:  # keep last week's files rather than leaving the folder empty
        return 0, 0
    groups = {g.id: g for g in ranked_groups(db)}
    drafts = [d for d in drafts if d["group_id"] in groups]  # its comments may have been deleted
    held_back = sum(bool(d["problems"]) for d in drafts)
    drafts = [d for d in drafts if not d["problems"]]
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.md"):
        old.unlink()
    for d in drafts:
        g = groups[d["group_id"]]
        front = yaml.safe_dump(
            {
                "title": d["title"],
                "format": d["format"],
                "question": d["question"],
                **({"asked_as": g.question} if d["question"] != g.question else {}),
                "group_id": group_label(g.id),
                "mentions": g.mentions,
                "latest_mention": g.latest.date().isoformat(),
                "products": [p.id for p in rules.products if p.url in d["body_md"]],
                "written_by": d["model"],
                "created": d["created_at"].date().isoformat(),
                "status": "draft, passed automatic checks, needs a person's review",
            },
            sort_keys=False,
            allow_unicode=True,
            width=1000,
        )
        threads = "\n".join(f"- [Comment {n}]({url})" for n, url in enumerate(g.example_urls, start=1))
        schema = json.dumps(
            json_ld(d["format"], d["title"], d["question"], d["body_md"]), indent=2, ensure_ascii=False
        )
        text = (
            f"---\n{front}---\n\n# {d['title']}\n\n{d['body_md'].strip()}\n\n"
            f'<script type="application/ld+json">\n{schema}\n</script>\n\n'
            f"---\n\n## Where people asked this\n\n"
            f"For the brand team, not for publishing. {g.mentions} comments asked this. The latest:\n\n{threads}\n"
        )
        path = folder / f"{d['format']}-{slug(d['question'])}.md"
        path.write_text(text, encoding="utf-8", newline="\n")
    return len(drafts), held_back


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60].rstrip("-")
