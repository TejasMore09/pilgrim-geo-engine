# Pilgrim GEO engine

A weekly system that tells a brand team three things about hair fall and hair growth:

1. **What people are asking**, grouped and ranked, with links to the discussions.
2. **What to write next**, with drafts that answer those questions.
3. **Whether it's working**: how often AI answers mention Pilgrim compared with Minimalist, Mamaearth,
   The Derma Co, Plum and WOW Skin Science.

Built for the Pilgrim AI Intern Challenge, Track 05. This is an unofficial prototype. Design decisions,
limits and costs are in [BUILD_LOG.md](BUILD_LOG.md).

> **Status:** under construction. The database schema and configuration are in place.

## Run it locally

You need [uv](https://docs.astral.sh/uv/) and a Postgres database.

```bash
cp .env.example .env      # then fill in the keys
uv sync
uv run geo check-config   # validate config/ without calling any service
uv run geo migrate        # create the tables
```

## Configuration

| File | What it controls |
|---|---|
| `config/buyer_questions.yaml` | The fixed questions asked to the AI models |
| `config/brands.yaml` | Tracked brands and how to recognise them |
| `config/queries.yaml` | YouTube searches and collection limits |
| `config/pilgrim_products.yaml` | The only product facts that drafts may use |

## Tests

```bash
uv run ruff check && uv run mypy
TEST_DATABASE_URL=postgresql://user@localhost:5432/geo_test uv run pytest
```

Database tests wipe their database, so they refuse any host other than `localhost`.
