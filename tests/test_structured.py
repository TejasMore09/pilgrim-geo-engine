from __future__ import annotations

from geo.pipeline.structured import json_ld

FAQ = """Early research looks at rosemary oil, but it isn't proven. [A trial](https://x.org/1) was small.

### How do I use it?

Warm a little and **massage** it in.

### Notes

Not a question, so it stays out.

| a | b |
|---|---|
"""


def test_faq_becomes_an_faq_page_with_plain_answers() -> None:
    schema = json_ld("faq", "Rosemary oil", "Does rosemary oil work?", FAQ)
    assert schema["@type"] == "FAQPage"
    first, second = schema["mainEntity"]
    assert first["name"] == "Does rosemary oil work?"
    assert (
        first["acceptedAnswer"]["text"]
        == "Early research looks at rosemary oil, but it isn't proven. A trial was small."
    )
    assert (second["name"], second["acceptedAnswer"]["text"]) == (
        "How do I use it?",
        "Warm a little and massage it in.",
    )


def test_blog_becomes_an_article() -> None:
    schema = json_ld(
        "blog", "Hair fall", "How can I stop hair fall?", "Start gently. " * 40 + "\n\n## More\n\nText"
    )
    assert schema["@type"] == "Article"
    assert schema["about"] == "How can I stop hair fall?"
    assert len(schema["description"]) <= 300 and schema["description"].endswith(".")
