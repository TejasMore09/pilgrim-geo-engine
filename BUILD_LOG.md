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
                                                 ├─ 1 share of voice  Gemini + Groq
                                                 ├─ 2 collect         YouTube Data API
                                                 ├─ 3 extract         rules, then Gemini
                                                 ├─ 4 group           rules, embeddings, then Gemini
                                                 ├─ 5 opportunities   score from demand, relevance, AI gap
                                                 ├─ 6 drafts          Gemini writes, code and Gemini check
                                                 └─ 7 export          output/*.csv, output/content/*.md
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
| 2026-12-20 | A brand counts for a question when it's in at least 2 of 3 answers | Count every mention; ask once | One-off mentions make the weekly number jump around. The raw counts and a stability figure are stored next to it. |
| 2026-12-20 | Brand mentions are found by code, not an LLM | Ask an LLM to list the brands | Free, repeatable and testable. Stored answers can be rescanned when the rules improve. |
| 2026-12-20 | Same prompt, temperature 0.2 and a 200-word limit for every model, every week | Default settings | The method has to stay the same for the trend to mean something. |
| 2026-12-20 | One trend measurement per day; a same-day repeat is saved separately as a "check" | Let reruns overwrite or add up | Reruns test stability without changing the trend. |
| 2026-12-20 | Plain SQL migrations with psycopg, no ORM | SQLAlchemy + Alembic | The schema is small, and the unique keys that prevent duplicates are easy to see. |
| 2026-12-20 | Every table has a natural key | Checking for duplicates in code | The database enforces it, so a rerun or a crash can't create duplicates. |
| 2026-12-20 | Product facts need `approved: true` before a draft can use them | Let the model use any product page | Pilgrim's pages include wording the challenge bans, such as "promote new hair growth in 28 days". A person decides what is safe to say. |
| 2026-12-20 | Share of voice runs first | Run steps in reading order | A measurement has to finish on its date, so it gets the shared daily AI quota before the other steps. |
| 2026-12-20 | Grouping uses code rules, then embeddings, then an LLM for close calls | Embeddings only; LLM only | Similarity alone can't separate them: different questions scored up to 0.954 and matching ones as low as 0.924. Code first rules out another brand, ingredient, product type or situation. At 0.965 or above it's a match; from 0.90 an LLM decides. |
| 2026-12-20 | Group ids and titles are permanent. The title is the real wording closest to all the others | LLM-written titles; merge groups later | An LLM title was often too broad. Stable ids let the manager follow a question from week to week. |
| 2026-12-20 | Questions rank by recent mentions, halving every 90 days | Total mentions | A question asked last week matters more than one from last year. `questions.csv` is in this order, so `mentions` isn't strictly descending. |
| 2026-12-20 | Opportunity score = 40% demand, 30% product fit, 30% AI gap | Demand only | AI gap is how often AI answers name a competitor and not Pilgrim, which is where content could help most. The weights are my judgement, not a measured result. |
| 2026-12-20 | Drafts only for top-30 questions with 5 or more mentions, each about a different kind of product | Highest score only | The first three drafts included two about shampoo, and one for a question three people asked. |
| 2026-12-20 | Drafts can use only approved product facts and nine sourced hair facts (`config/hair_facts.yaml`) | Let the model use what it knows | Every number, link and product property in a draft is checked against those files by code. |

## 4. Cases handled

- **Two runs at once:** the database allows only one active run.
- **Biased questions:** a buyer question that names a tracked brand is rejected when the config loads.
- **Ordinary words that are also brands:** "plum oil", "Wow!" and "a minimalist routine" don't count as
  mentions. These names need the brand's capitalisation and a product word or another brand nearby.
- **Interrupted measurement:** each answer is saved as it arrives. A rerun asks only for the missing ones.
- **Daily quota reached:** the run stops that model, keeps its answers and records how many calls are left.
- **Per-minute limits:** calls are spaced by request and token limits, and short waits are retried.
- **Cut-off answers:** an answer that stops early is rejected, because a missing brand could be past the cut.
- **Questions edited mid-measurement:** refused, so one measurement never mixes two question sets.
- **A run that dies:** the next run takes over once it has been silent for 20 minutes.
- **Comments that aren't questions:** rules removed 1,894 of 4,039 comments before any AI call.
- **Questions that need the video to make sense** ("how often should I use it?") are dropped.
- **Hindi and Hinglish comments** are read and turned into English questions.
- **A new group that repeats an old one** joins it when it gets its title, so the old id survives.
- **Medical questions** (minoxidil, pregnancy, thyroid) are reported but never drafted.
- **Unsafe drafts:** rewritten up to twice with the problems listed. If one still fails it's marked blocked
  and not exported.
- **A run that writes fewer than three drafts:** last week's drafts stay in place.
- **A draft someone has already reviewed** isn't rewritten unless the facts or instructions change.
- **A service that asks for payment:** the run stops using it and says so.
- **Tests hitting real data:** database tests wipe their database, so they refuse any non-local host.

## 5. What didn't work, and where I corrected the AI

- **Grounded Gemini on the free tier.** The original plan was to use Gemini with Google Search for cited
  sources. The pricing page shows it isn't free for the Gemini 3 Flash models, and the older model that
  does include it returned 404 for this project. Replaced with the Groq browser-search sample.
- **Three-day measurement.** The AI first planned to spread grounded calls over three days to fit a
  20-a-day limit. I rejected that: a measurement has to finish in one day.
- **Biased buyer questions.** The AI's draft set had two redensyl questions, and redensyl is Pilgrim's hero
  ingredient. It replaced one itself (q09), and I replaced the other (q08) before freezing the set.
- **First CI run failed.** A test passed on my machine but depended on the order of a Python set. The error
  message now always names the brand the same way.
- Asked the AI to stop committing; I run every git command myself after reviewing git status.
- **The Gemini key wasn't on the free tier.** The AI assumed it was and never checked. After 426 Gemini calls
  on 20 December, Gemini returned "HTTP 402: Your prepayment credits are depleted", which is a prepaid
  project's error. Work with that key stopped there. The fix is a key from a project without billing.
- **The first question groups were poor.** Most of the top 10 were versions of "How to stop heavy hair fall",
  and some made no sense alone ("Is this product good?"). Reading inside the groups showed worse: Dove, Sebamed
  and Wishcare questions shared one group. The AI judge kept agreeing that different brands were "the same
  question", so code now rules those out first. The groups were rebuilt from scratch before anything used them.
- **The measurement crashed at the very end.** Groq sent an empty search result in a form the code didn't expect.
  The answers were already saved, so the rerun only asked for the missing ones.
- **Account id in error messages.** Groq's error text included the account's organisation id, which the public
  Runs page would have shown. Ids are now removed before anything is stored.
- **A draft was too negative.** To avoid a claim, it said "Rosemary oil does not grow hair". The evidence is small
  and early, so that goes as far beyond it as a promise would. Drafts must now say it isn't proven.
- **Outdated quota assumption.** I planned for YouTube search costing 100 units a call. Google's docs now
  give search its own limit of 100 calls a day, separate from the 10,000 units for other calls.

## 6. What's missing or fragile

- **YouTube derived-metrics amendment (compliance).** YouTube's policies restrict aggregating API data and
  creating derived metrics, and offer an amendment that has to be accepted by form. I haven't submitted it
  for this prototype. It should be settled before any real use. Already in place: no usernames stored and
  no raw comments committed, and comment text refreshed or removed within 30 days.
- **The drafts in `output/content/` are one version behind.** They were written before the rules on evidence and
  product properties were tightened. The FAQ still says rosemary oil "does not grow hair" and the blog calls a
  serum "water-based". The next run with a working Gemini key rewrites them.
- **The cited-sources sample has 16 of 20 answers.** Groq's daily tokens ran out. Most sites are cited once, so
  it shows examples, not a ranking.
- **Share of voice answers vary.** For brands that came up, all three repeats agreed 41% of the time on Gemini and
  60% on gpt-oss-120b. Small week-to-week changes are noise. Only one date has been measured so far.
- **These are API models, not the apps.** ChatGPT or the Gemini app may search the web and answer differently.
- **Some groups are still loose.** "How can I stop hair fall?" also holds a few comments about jaundice or a
  medicine, because the situation list doesn't cover them.
- **The test sets are small, and I tuned on them.** 25 of 26 comments and 29 of 29 question pairs are right, but
  the pairs include the mistakes I was fixing, so expect lower accuracy on new comments.
- **YouTube only.** People who ask on Reddit, Quora or Instagram aren't counted.
- **Free-tier limits can change without notice.** Groq currently allows 100 requests and 200,000 tokens a day on
  this model. One full measurement with the search sample can use more tokens than that.

## 7. Running cost

**Target: ₹0 a month, on free tiers.** Neon, Groq, YouTube and GitHub Actions are used on free plans. Gemini was
not: see section 5. What those calls cost still has to be checked on the AI Studio billing page.

Measured on 20 December 2026. This is a build day with several rebuilds, so a normal week should use much less:

| Service | Calls | Tokens |
|---|---|---|
| gemini-3.5-flash-lite | 343 | 709,624 |
| gemini-3.8-flash (drafts) | 12 | 69,676 |
| gemini-embedding-001 | 71 | not recorded |
| Groq gpt-oss-120b | 77 | 224,445 |
| YouTube search | 24 | |
| YouTube comments | 149 | |
