"""Live checks of the two LLM steps against small hand-labelled sets. Uses about 4 Gemini calls.

Run with: uv run python evals/run.py
"""

from __future__ import annotations

from pathlib import Path

import yaml

from geo.llm import Gemini
from geo.pipeline.extract import read_batch, worth_reading
from geo.pipeline.group import MAYBE, SAME, judge, unit
from geo.pipeline.specifics import SpecificsFinder, could_match
from geo.settings import get_settings

HERE = Path(__file__).parent


def check_extraction(gemini: Gemini, model: str) -> tuple[int, int]:
    cases = yaml.safe_load((HERE / "comments.yaml").read_text(encoding="utf-8"))["comments"]
    read = [c for c in cases if worth_reading(c["text"])]
    found: dict[str, list[str]] = {}
    for item in read_batch(gemini, model, [c["text"] for c in read]):
        found.setdefault(read[item.comment - 1]["text"], []).append(item.question)
    right = 0
    for case in cases:
        questions = " ".join(found.get(case["text"], [])).lower()
        good = any(w in questions for w in case["words"]) if case["signal"] else not questions
        right += good
        if not good:
            print(f"  WRONG: {case['text']} -> {questions or 'nothing'}")
    return right, len(cases)


def check_grouping(gemini: Gemini, model: str, embed_model: str) -> tuple[int, int]:
    data = yaml.safe_load((HERE / "question_pairs.yaml").read_text(encoding="utf-8"))
    pairs, finder = data["pairs"], SpecificsFinder(data["names"])
    possible = [could_match(finder.find(p["a"]), finder.find(p["b"])) for p in pairs]
    vectors = unit(gemini.embed(embed_model, [q for p in pairs for q in (p["a"], p["b"])]))
    scores = [float(vectors[2 * i] @ vectors[2 * i + 1]) for i in range(len(pairs))]
    answers = {i: True for i, s in enumerate(scores) if possible[i] and s >= SAME}
    unsure = [i for i, s in enumerate(scores) if possible[i] and MAYBE <= s < SAME]
    verdicts = judge(gemini, model, [(pairs[i]["b"], [pairs[i]["a"]]) for i in unsure])
    answers |= {i: v is not None for i, v in zip(unsure, verdicts, strict=True)}
    right = 0
    for i, pair in enumerate(pairs):
        good = answers.get(i, False) == pair["same"]
        right += good
        if not good:
            print(f"  WRONG ({scores[i]:.3f}): {pair['a']} / {pair['b']}")
    return right, len(pairs)


def main() -> None:
    settings = get_settings()
    gemini = Gemini(settings.require("google_api_key"))
    print("extraction: {}/{} correct".format(*check_extraction(gemini, settings.extract_model)))
    print(
        "grouping:   {}/{} correct".format(
            *check_grouping(gemini, settings.extract_model, settings.embed_model)
        )
    )


if __name__ == "__main__":
    main()
