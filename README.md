# Pilgrim GEO engine

A weekly system that tells a brand team three things about hair fall and hair growth:

1. **What people are asking**, grouped and ranked, with links to the discussions.
2. **What to write next**, with drafts that answer those questions.
3. **Whether it's working**: how often AI answers mention Pilgrim compared with Minimalist, Mamaearth,
   The Derma Co, Plum and WOW Skin Science.

Built for the Pilgrim AI Intern Challenge, Track 05. This is an unofficial prototype. Design decisions,
limits and costs are in [BUILD_LOG.md](BUILD_LOG.md).

## Live

- **Dashboard:** https://pilgrim-geo-engine.vercel.app
- **API:** https://pilgrim-geo-api-736q.onrender.com, with interactive docs at
  [`/docs`](https://pilgrim-geo-api-736q.onrender.com/docs)

Both are on free plans. The API sleeps after 15 minutes without visits, so the first page can take up to a
minute. If it shows an error, reload.

## Results

Updated by the weekly run:

- [`output/questions.csv`](output/questions.csv): the top 30 question groups asked under at least two videos
- [`output/questions_medical.csv`](output/questions_medical.csv): medical questions, listed apart and never used for content
- [`output/share_of_voice.csv`](output/share_of_voice.csv): brand mentions per model and week
- [`output/share_of_voice_stability.csv`](output/share_of_voice_stability.csv): how much repeated answers agreed
- [`output/share_of_voice_intervals.csv`](output/share_of_voice_intervals.csv): the trend numbers with a 95% range
- [`output/other_brands.csv`](output/other_brands.csv): untracked brands the same AI answers named
- [`output/citations.csv`](output/citations.csv): sites an AI model cited when it could search the web
- [`output/content/`](output/content): three content drafts

## Run it locally

You need [uv](https://docs.astral.sh/uv/) and a Postgres database.

```bash
cp .env.example .env      # then fill in the keys
uv sync
uv run geo check-config   # validate config/ without calling any service
uv run geo run            # the whole pipeline; safe to repeat
uv run uvicorn geo.api:app --reload   # the API, with docs at http://localhost:8000/docs
```

Other commands:

| Command | What it does |
|---|---|
| `geo run --only group` | Runs one step: collect, extract, group, share_of_voice, opportunities, drafts or export |
| `geo sov-check` | Repeats the share-of-voice measurement outside the trend, to test stability |
| `geo sov-rescan` | Re-detects brands in stored answers after editing `config/brands.yaml` |
| `python evals/run.py` | Checks extraction and grouping against hand-labelled examples |

To deploy it, see [DEPLOY.md](DEPLOY.md).

## How share of voice is measured

- The same 20 buyer questions every week, none of which names a tracked brand.
- Each question is asked 3 times per model, with the same prompt and settings.
- A brand counts for a question when it appears in at least 2 of the 3 answers.
- `answers_mentioning` is the number of questions where the brand counts. `total_questions` is 20.
- The models answer from memory ("ungrounded"). A separate sample with web search shows which sites get cited.
- Running again on the same day asks nothing twice. A new week adds new rows.

## Configuration

| File | What it controls |
|---|---|
| `config/buyer_questions.yaml` | The fixed questions asked to the AI models |
| `config/brands.yaml` | Tracked brands and how to recognise them |
| `config/queries.yaml` | YouTube searches and collection limits |
| `config/pilgrim_products.yaml` | The only product facts that drafts may use |
| `config/hair_facts.yaml` | General hair-care facts for drafts, each with its source |

## Tests

```bash
uv run ruff check && uv run mypy
TEST_DATABASE_URL=postgresql://user@localhost:5432/geo_test uv run pytest
```

Database tests wipe their database, so they refuse any host other than `localhost`.
