from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from geo import config
from geo.settings import CONFIG_DIR, MissingSettingError, Settings


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    for file in CONFIG_DIR.glob("*.yaml"):
        shutil.copy(file, tmp_path)
    return tmp_path


def test_shipped_config_is_valid() -> None:
    assert len(config.load_buyer_questions().questions) == 20
    assert config.load_brands().names == [
        "Pilgrim",
        "Minimalist",
        "Mamaearth",
        "The Derma Co",
        "Plum",
        "WOW Skin Science",
    ]
    assert config.load_queries().queries
    assert config.load_products().products


def test_buyer_question_naming_a_tracked_brand_is_rejected(folder: Path) -> None:
    (folder / "buyer_questions.yaml").write_text(
        'questions:\n  - { id: q01, text: "Is Mamaearth onion shampoo good?" }\n', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="Mamaearth"):
        config.load_buyer_questions(folder)


def test_question_set_fingerprint_changes_with_the_text() -> None:
    one = config.BuyerQuestions.model_validate(
        {"questions": [{"id": "q1", "text": "Which shampoo is best?"}]}
    )
    two = config.BuyerQuestions.model_validate(
        {"questions": [{"id": "q1", "text": "Which shampoo is good?"}]}
    )
    assert one.fingerprint != two.fingerprint


def test_misspelled_key_is_an_error(folder: Path) -> None:
    path = folder / "queries.yaml"
    path.write_text(
        path.read_text(encoding="utf-8").replace("videos_per_search", "videos_per_serch"), "utf-8"
    )
    with pytest.raises(ValidationError):
        config.load_queries(folder)


def test_only_approved_products_reach_drafts() -> None:
    base = {"name": "A", "short_name": "A", "url": "u", "type": "oil", "topics": [], "facts": ["x"]}
    products = config.Products.model_validate(
        {"products": [{**base, "id": "a", "approved": True}, {**base, "id": "b"}]}
    )
    assert [p.id for p in products.approved] == ["a"]


def test_missing_secret_names_the_variable_and_secrets_stay_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("GOOGLE_API_KEY", "not-a-real-key")
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    with pytest.raises(MissingSettingError, match="GROQ_API_KEY"):
        settings.require("groq_api_key")
    assert "not-a-real-key" not in repr(settings)


def test_a_pasted_newline_is_stripped_from_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    # A key ending in a newline makes every request fail with LocalProtocolError (illegal header value).
    monkeypatch.setenv("GROQ_API_KEY", "not-a-real-key\n")
    monkeypatch.setenv("GOOGLE_API_KEY", "  \n")
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.require("groq_api_key") == "not-a-real-key"
    with pytest.raises(MissingSettingError):
        settings.require("google_api_key")
