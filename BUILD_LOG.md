# Build log

Track 05: GEO/AEO visibility engine. Updated with each step.

## 1. Problem and user

**User:** a brand manager at Pilgrim, not an engineer.

Shoppers increasingly ask AI assistants which hair product to buy. If Pilgrim isn't in the answer, it
loses the customer before they reach a store. The brand team can't currently see what people ask, what
to write about it, or whether the content is working. This system answers those three questions every week.

## 2. Parts and data flow

```
GitHub Actions (weekly cron + manual) ──┐
FastAPI admin routes ───────────────────┼──> src/geo/pipeline/  (plain Python functions)
CLI ────────────────────────────────────┘        │
                                                 ├─ 1 collect         YouTube Data API
                                                 ├─ 2 extract         Gemini
                                                 ├─ 3 group           Gemini embeddings
                                                 ├─ 4 share of voice  Gemini + Groq
                                                 ├─ 5 opportunities and drafts  Gemini
                                                 └─ 6 export          output/*.csv, output/content/*.md
                                                 │
                                          Neon Postgres ──> FastAPI (Render) ──> Next.js dashboard (Vercel)
```

The pipeline logic lives in one place. The API, the CLI and the scheduled workflow all call it.

## 3. Key decisions

| Date | Decision | Options considered | Why |
|---|---|---|---|
| 2026-12-20 | YouTube comments are the signal source | Reddit API, Reddit RSS, scraping | Reddit's self-service API closed in November 2025 and new API requests stopped on 31 October 2026 (as I understand it). A subreddit `search.rss` URL returned "Not Found" when I tested it on 20 December 2026. Logged-in scraping isn't allowed. YouTube has an official API, and Indian hair-fall videos have active comments in English and Hinglish. Sources sit behind an interface, so Reddit can be added if access is granted. |
| 2026-12-20 | Share of voice uses `gemini-3.5-flash-lite` and Groq `openai/gpt-oss-120b`, both ungrounded, 20 questions × 3 repeats | Grounded Gemini, Groq Llama models, paid tier | Both are free and finish in one day. Groq's Llama models are now enterprise only. |
| 2026-12-20 | Cited sources come from a separate sample: Groq with browser search, once per question | Grounded `gemini-2.5-flash-lite`; search on all 60 calls | Gemini's grounded model returned 404 "no longer available to new users" in preflight. A search call uses about 6,200 tokens against about 700 for a plain one, so 60 would exceed Groq's 200,000 tokens a day. |
| 2026-12-20 | Plain SQL migrations with psycopg, no ORM | SQLAlchemy + Alembic | The schema is small, and the unique keys that prevent duplicates are easy to see. |
| 2026-12-20 | Every table has a natural key | Checking for duplicates in code | The database enforces it, so a rerun or a crash can't create duplicates. |
| 2026-12-20 | Product facts need `approved: true` before a draft can use them | Let the model use any product page | Pilgrim's pages include wording the challenge bans, such as "promote new hair growth in 28 days". A person decides what is safe to say. |

## 4. Cases handled

- **Two runs at once:** the database allows only one active run.
- **Biased questions:** a buyer question that names a tracked brand is rejected when the config loads.
- **Tests hitting real data:** database tests wipe their database, so they refuse any non-local host.

## 5. What didn't work, and where I corrected the AI

- **Grounded Gemini on the free tier.** The original plan was to use Gemini with Google Search for cited
  sources. The pricing page shows it isn't free for the Gemini 3 Flash models, and the older model that
  does include it returned 404 for this project. Replaced with the Groq browser-search sample.
- **Three-day measurement.** The AI first planned to spread grounded calls over three days to fit a
  20-a-day limit. I rejected that: a measurement has to finish in one day.
- **Outdated quota assumption.** I planned for YouTube search costing 100 units a call. Google's docs now
  give search its own limit of 100 calls a day, separate from the 10,000 units for other calls.

## 6. What's missing or fragile

- **YouTube derived-metrics amendment (compliance).** YouTube's policies restrict aggregating API data and
  creating derived metrics, and offer an amendment that has to be accepted by form. I haven't submitted it
  for this prototype. It should be settled before any real use. Already in place: no usernames stored and
  no raw comments committed. Planned with the collector: comment text refreshed or removed within 30 days.
- **Free-tier limits can change without notice.** Groq currently allows 100 requests a day on this model,
  which is enough for one full measurement a day.

## 7. Running cost

₹0 a month so far: every service is on a free tier. Measured usage will be added after the first full run.
