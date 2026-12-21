"""The editable YAML files in config/, validated when loaded so a bad edit fails early and clearly."""

from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from geo.settings import CONFIG_DIR


class Strict(BaseModel):
    """A typo in a key is an error, not a silently ignored setting."""

    model_config = ConfigDict(extra="forbid")


class Brand(Strict):
    name: str
    aliases: list[str] = []
    ambiguous: list[str] = []
    not_before: list[str] = []
    not_after: list[str] = []
    domains: list[str] = []


class BrandConfig(Strict):
    own_brand: str
    brands: list[Brand] = Field(min_length=1)
    product_words: list[str]
    other_brands: list[Brand] = []  # not tracked in share of voice, but never named in drafts

    @model_validator(mode="after")
    def _check(self) -> Self:
        names = [b.name for b in self.brands]
        names += [b.name for b in self.other_brands]
        if len(set(names)) != len(names):
            raise ValueError("brand names must be unique, across brands and other_brands")
        if self.own_brand not in names:
            raise ValueError(f"own_brand '{self.own_brand}' is not in the brand list")
        return self

    @property
    def names(self) -> list[str]:
        return [b.name for b in self.brands]


class BuyerQuestion(Strict):
    id: str
    text: str = Field(min_length=10)


class BuyerQuestions(Strict):
    questions: list[BuyerQuestion] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> Self:
        ids = [q.id for q in self.questions]
        if len(set(ids)) != len(ids):
            raise ValueError("buyer question ids must be unique")
        return self

    @property
    def fingerprint(self) -> str:
        """Changes when any question changes, so the dashboard can mark where a trend breaks."""
        joined = "\n".join(f"{q.id}={q.text}" for q in self.questions)
        return hashlib.sha256(joined.encode()).hexdigest()[:12]


class Query(Strict):
    text: str
    language: Literal["en", "hi"]


class CollectLimits(Strict):
    videos_per_search: int = Field(ge=1, le=50)
    comment_pages_per_video: int = Field(ge=1, le=10)
    max_new_comments_per_run: int = Field(ge=1)
    recent_upload_days: int = Field(ge=1)


class Queries(Strict):
    queries: list[Query] = Field(min_length=1)
    limits: CollectLimits


class Product(Strict):
    id: str
    approved: bool = False
    name: str
    short_name: str
    url: str
    type: str
    topics: list[str]
    facts: list[str] = Field(min_length=1)
    page_claims_not_used: list[str] = []


class Products(Strict):
    products: list[Product]

    @property
    def approved(self) -> list[Product]:
        return [p for p in self.products if p.approved]


class HairFact(Strict):
    id: str
    text: str
    source: str
    url: str
    tags: list[str] = []  # words that say which questions it helps with


class HairFacts(Strict):
    facts: list[HairFact] = Field(min_length=1)


def _read(name: str, folder: Path) -> Any:
    return yaml.safe_load((folder / name).read_text(encoding="utf-8"))


def load_brands(folder: Path = CONFIG_DIR) -> BrandConfig:
    return BrandConfig.model_validate(_read("brands.yaml", folder))


def load_buyer_questions(folder: Path = CONFIG_DIR) -> BuyerQuestions:
    questions = BuyerQuestions.model_validate(_read("buyer_questions.yaml", folder))
    for brand in load_brands(folder).brands:
        for name in {brand.name, *brand.aliases, *brand.ambiguous}:
            for q in questions.questions:
                if re.search(rf"\b{re.escape(name)}\b", q.text, re.IGNORECASE):
                    raise ValueError(
                        f"{q.id} names the tracked brand {brand.name}, which would bias share of voice"
                    )
    return questions


def load_queries(folder: Path = CONFIG_DIR) -> Queries:
    return Queries.model_validate(_read("queries.yaml", folder))


def load_products(folder: Path = CONFIG_DIR) -> Products:
    return Products.model_validate(_read("pilgrim_products.yaml", folder))


def load_hair_facts(folder: Path = CONFIG_DIR) -> HairFacts:
    return HairFacts.model_validate(_read("hair_facts.yaml", folder))


@lru_cache
def brand_config() -> BrandConfig:
    return load_brands()
