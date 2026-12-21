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
| 2026-12-21 | A question counts as recurring only if it was asked under at least 2 videos. Medical questions get their own list | Count every group; score medical questions and mark them unsuitable | A review found the top list mixed in questions about one video and about medicines. A question under one video is often a reply to that video. Medical questions are real demand but not for a cosmetics brand, so they are in `output/questions_medical.csv` and their own dashboard section, and are never scored. |
| 2026-12-20 | Drafts can use only approved product facts and nine sourced hair facts (`config/hair_facts.yaml`) | Let the model use what it knows | Every number, link and product property in a draft is checked against those files by code. |
| 2026-12-21 | The API runs on Render, the dashboard on Vercel, the weekly job on GitHub Actions | One server doing everything; cron on Render | All free. Render's free plan has no cron jobs and sleeps, so the schedule lives in GitHub Actions, which also commits `output/`. The dashboard reads the API on every visit, so new results show without a redeploy. |
| 2026-12-21 | A question about another brand's product becomes a brand-free page about that product type or ingredient, scored like any other | Skip it as "another brand's product" | "Is Mamaearth rosemary shampoo effective?" was asked 17 times: it shows people want a rosemary shampoo. The scoring model writes a question that names no brand ("What should you look for in a rosemary shampoo?"), and code refuses it if it names any brand. Drafts can't name 46 untracked brands either, listed in `config/brands.yaml`. |
| 2026-12-21 | Each share-of-voice number shows a 95% Wilson interval, and untracked brands named in the same answers are counted | Show the bare count; track more brands | With 20 questions, Pilgrim's 5 of 20 on Gemini has a range of 11% to 47%, so a move of two or three questions is noise. The other-brands count, from stored answers with no new calls, showed brands we don't track named more than the tracked ones: L'Oreal in 46 and Biotique in 36 of 60 gpt-oss-120b answers. Both go in separate CSVs, so `share_of_voice.csv` keeps its columns. |
| 2026-12-21 | Drafts use the format their scoring chose, get mostly different hair facts, describe Pilgrim products positively from their facts, and carry FAQPage or Article JSON-LD | One draft per format; every fact in every draft; state each product's limits | A review found all three drafts repeated the same advice, opened with what doesn't work, and used formats the scoring hadn't picked. Facts are tagged and shared out so each page gets 3 or 4. Code flags a denial in the opening or next to a Pilgrim product, and leaves the limits to the advice to see a doctor. |
| 2026-12-21 | A saved draft is rechecked against today's code checks at every export; one that fails is held back from `output/content/` and shown as "Needs rewrite" with the reason | Keep publishing it until the next rewrite | A check added later (negative openings) caught an older draft. A file that fails today's rules shouldn't sit in the output for a week. The checks are code only, so this costs no calls. |

### Why these YouTube searches

Each search runs twice a week, by relevance and by newest upload, and takes the top 10 videos each time.

| Search | Why it's there |
|---|---|
| hair fall solution | The broadest English phrasing. It catches people who don't know yet what product they want. |
| hair fall control shampoo india | Shampoo is the product most people try first, and Pilgrim sells two anti-hair-fall shampoos. |
| hair growth serum review india | Review videos are where people ask "which is better", and Pilgrim's Redensyl serum competes there. |
| redensyl serum review | Redensyl is the ingredient Pilgrim leads with, so questions about it are closest to a buying decision. |
| rosemary oil for hair growth | Rosemary is Pilgrim's second range and the most talked-about home ingredient. |
| rosemary water hair fall results | Results videos are where people ask "does it work" and "how long". |
| hair thinning women india | To reach women's questions that general hair-fall videos may miss, such as thinning after childbirth. |
| hair fall routine for men india | To reach men's routine questions, since men are part of Pilgrim's market. |
| baal jhadna kaise roke, hair fall kaise roke | Hinglish phrasings. Many Indian viewers search and comment this way. |
| baal badhane ka tarika | Hinglish for "how to grow hair": the growth side of the topic. |
| बाल झड़ना कैसे रोके | The same question in Devanagari, which finds a different set of Hindi videos. |

The list is my judgement. It wasn't tested against other searches, and the dashboard can only show questions from the
videos these searches find.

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
- **Medical questions** (minoxidil, pregnancy, thyroid, vitamins) are listed apart and never scored or drafted.
- **A question that names another brand** is answered as a page about the product type. If no brand-free
  question can be written, it's skipped and says why.
- **A question asked under only one video** isn't counted as recurring, so it can't reach the top 30.
- **Unsafe drafts:** rewritten up to twice with the problems listed. If one still fails it's marked blocked
  and not exported.
- **A run that writes fewer than three drafts:** last week's drafts stay in place.
- **A draft someone has already reviewed** isn't rewritten unless the facts or instructions change, or it fails a
  check added since. Then it's sent back with only those problems to fix.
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
- **The Gemini key wasn't on the free tier.** My first key came from a prepaid, billed project (my Talent Scout
  project). About 426 calls cost roughly ₹14 before Gemini stopped with "HTTP 402: Your prepayment credits are
  depleted". My mistake: I didn't check which key it was, and the AI assumed it was free without checking either.
  The pipeline now runs only on a key from a free-tier project, and it stops if a service asks for payment.
- **The first question groups were poor.** Most of the top 10 were versions of "How to stop heavy hair fall",
  and some made no sense alone ("Is this product good?"). Reading inside the groups showed worse: Dove, Sebamed
  and Wishcare questions shared one group. The AI judge kept agreeing that different brands were "the same
  question", so code now rules those out first. The groups were rebuilt from scratch before anything used them.
- **The measurement crashed at the very end.** Groq sent an empty search result in a form the code didn't expect.
  The answers were already saved, so the rerun only asked for the missing ones.
- **Account id in error messages.** Groq's error text included the account's organisation id, which the public
  Runs page would have shown. Ids are now removed before anything is stored.
- **The first drafts over-claimed.** The FAQ said rosemary oil "does not grow hair", but the evidence is small and
  early, so a flat no goes as far beyond it as a promise would. The blog called a serum "water-based" without a
  source. I had the checks extended to catch both, and the three drafts were rewritten.
- **The rewritten drafts passed the checks and still over-claimed.** Reading them against the facts file found
  "Rosemary itself does not cause shedding", "Much of what looks like hair fall is actually strand breakage", and
  products that "reduce breakage" when the facts don't say so. The AI reviewer had passed all of them. Code now
  checks for these too, also in drafts already saved, and the three drafts were corrected.
- **Outdated quota assumption.** I planned for YouTube search costing 100 units a call. Google's docs now
  give search its own limit of 100 calls a day, separate from the 10,000 units for other calls.
- **Both GitHub runs on 21 December burned the 2-hour limit and saved nothing.** The GitHub secrets had a trailing
  newline, so every call failed with `LocalProtocolError` before it was sent. The code retried each one with
  back-off as if it were a passing network error, even though it could never succeed: share of voice took about
  90 minutes to give up, and collect ran out the clock. I found the cause in the logs and re-entered all four
  secrets. Config now strips whitespace from every key and secret when it loads, with a test. Next improvement:
  fail fast on auth and protocol errors (401, 403, `LocalProtocolError`) instead of retrying them, so a bad key
  stops a run in seconds rather than hours.

## 6. What's missing or fragile

- **The share-of-voice trend may not move when Pilgrim publishes.** Both models answer from what they learned in
  training ("ungrounded"). A page published this week won't change their answers until the models are retrained,
  which can take months and isn't in Pilgrim's control. So the weekly line mainly shows how the models see the brands
  today, and it's a baseline rather than a way to measure content. Assistants that search the web (ChatGPT search,
  Gemini with Google, Perplexity) can pick up a new page within days. Next step: make a search-enabled series the
  main trend, with the same 20 questions, and keep the ungrounded series as the baseline. This needs Groq token
  budget. A search call uses about 6,200 tokens against about 700 for a plain one, so 20 questions × 3 repeats with
  search is about 370,000 tokens, nearly double Groq's free 200,000 a day. It would need a paid tier, a run split
  over two days, or one repeat per question with wider error bars.
- **The comment sample leans towards smaller and newer videos.** Each video gives at most one page of comments, the
  100 newest. A video with 5,000 comments counts the same as one with 100, so its questions are under-counted, and
  older comments on busy videos are never read. This was done on purpose, so a few viral videos can't crowd out
  the rest. But mention counts compare questions inside this sample and aren't shares of all hair-fall questions in
  India. YouTube's own search ranking also decides which videos are in the sample at all.
- **YouTube derived-metrics amendment (compliance).** YouTube's policies restrict aggregating API data and
  creating derived metrics, and offer an amendment that has to be accepted by form. I haven't submitted it
  for this prototype. It should be settled before any real use. Already in place: no usernames stored and
  no raw comments committed, and comment text refreshed or removed within 30 days.
- **The drafts still need a person to read them.** The checks look for known kinds of over-claim, so a new kind can
  get through, as section 5 shows.
- **The cited-sources sample has 19 of 20 answers.** For q19, a Hinglish shampoo question, the model answered without
  searching and Groq rejected the call, four times in a row. Most sites are cited once, so the sample shows examples,
  not a ranking.
- **Share of voice answers vary.** For brands that came up, all three repeats agreed 41% of the time on Gemini and
  60% on gpt-oss-120b. Small week-to-week changes are noise. Only one date has been measured so far.
- **The first weekly runs on GitHub saved nothing.** The scheduled cron (`47 3 * * 1`, 09:17 IST) did fire on
  21 December 2026, but about 7.5 hours late, at 16:42 IST. GitHub doesn't guarantee schedule timing. Before that I
  had started a run by hand at 13:55 IST. GitHub cancelled both at the 2-hour job limit, during the collect step.
  The cause was the same in both: every Gemini, Groq and YouTube call failed before it was sent, with httpx's
  `LocalProtocolError` (an illegal header value). That is what a key with a trailing newline or space does, and the
  same keys work from `.env`. Each failed call was retried with back-off, so share of voice took about 90 minutes to
  give up on all 140 answers, and collect used the rest of the time. Work is saved per answer and per comment, so the
  next run starts where this one stopped; here nothing had been saved. The fix: settings now strip spaces and
  newlines from every secret, and the GitHub secrets should be saved again without one. Still to do: stop retrying an
  error that can never succeed, and give share of voice its own job so one step can't use the whole 2 hours. A run
  that stops reporting for 20 minutes is now shown as failed rather than running. The cron stays for next Monday.
- **The API sleeps on Render's free plan.** After 15 minutes without visits, the first request takes up to a minute,
  and the dashboard may show an error until it wakes. A paid plan or a keep-alive ping would fix it.
- **These are API models, not the apps.** ChatGPT or the Gemini app may search the web and answer differently.
- **"How can I stop hair fall?" is a catch-all.** G-0621 has 105 mentions from 23 videos because many comments ask
  it with no detail, and grouping can only join a comment to the closest existing question. A few are about
  jaundice or a medicine. Next I'd split it by the situation people mention (after an illness, stress, hard water,
  oiling, dandruff, season, breakage rather than shedding), using code rules first. G-0621 would stay as the parent
  id, and a sub-group would be created only once it has 5 or more mentions from at least 2 videos.
- **The test sets are small, and I tuned on them.** 25 of 26 comments and 29 of 29 question pairs are right, but
  the pairs include the mistakes I was fixing, so expect lower accuracy on new comments.
- **YouTube only.** People who ask on Reddit, Quora or Instagram aren't counted.
- **The drafting model's free daily quota is small.** On 21 December it stopped after 11 calls on the free key, with
  one of three drafts rewritten. Google resets it at midnight Pacific time, 13:30 in India. At 21:00 IST it
  answered "high demand" (HTTP 503) to every attempt and then reported the daily limit reached, so the third draft
  (the shampoo FAQ) was written by `gemini-3.5-flash-lite` instead, under the same checks. Its front matter says so.
- **Free-tier limits can change without notice.** Groq currently allows 100 requests and 200,000 tokens a day on
  this model. One full measurement with the search sample can use more tokens than that.

## 7. Running cost

**Target: ₹0 a month, on free tiers.** Neon, Groq, YouTube, GitHub Actions and now Gemini are used on free plans.

**Spent so far: roughly ₹14**, for about 426 Gemini calls on a prepaid key used by mistake (see section 5). The
pipeline now runs only on a free-tier key.

Measured on 20 December 2026 (UTC). This is a build day with several rebuilds, so a normal week should use much less:

| Service | Calls | Tokens |
|---|---|---|
| gemini-3.5-flash-lite, prepaid key | 343 | 709,624 |
| gemini-3.8-flash (drafts), prepaid key | 12 | 69,676 |
| gemini-embedding-001, prepaid key | 71 | not recorded |
| gemini-3.5-flash-lite, free key | 6 | 11,677 |
| gemini-3.8-flash (drafts), free key | 9 | 47,573 |
| Groq gpt-oss-120b | 80 | 243,910 |
| YouTube search | 24 | |
| YouTube comments | 149 | |

**A normal week (estimate).** After the first run, a week only reads new comments and rewrites drafts whose inputs
changed. These figures come from the counts above and the stored data: 428 comments were posted in the last 7 days
on the videos already tracked, and about a quarter of comments become questions.

| Step | Calls a week | Tokens a week |
|---|---|---|
| Share of voice, Gemini flash-lite (20 × 3) | 60 | about 45,000 |
| Share of voice, Groq gpt-oss-120b (20 × 3, plus 20 with search) | 80 | 170,000 to 245,000 |
| Extract, Gemini flash-lite (about 500 new comments, 40 a call) | 10 to 15 | about 40,000 |
| Group, embeddings and the close-call judge | 5 to 10 | about 15,000 |
| Opportunities (one rating call, one embedding call) | 2 | about 10,000 |
| Drafts, gemini-3.8-flash | 0 if nothing changed, up to about 12 | 0 to 75,000 |
| YouTube | 24 searches, about 150 comment pages, about 80 refresh calls every third week | |

That is about **₹0 a week** on free tiers. Two limits are close:
- Groq's 200,000 tokens a day. On a heavy week the search sample can stop before all 20 questions.
- The drafting model's small free daily quota. If all three drafts need rewriting, they may finish the next day.

On paid keys, the Gemini part would be roughly ₹3 to ₹5 a week, scaled from the ₹14 for about 780,000 tokens on the
build day. Neon, Render, Vercel and GitHub Actions stay on free plans.

## 8. How the work was done

The AI (Claude Code) wrote the code, the tests and most of this log. I reviewed each step and ran every git command
myself: the AI never ran `git add`, `git commit` or `git push`. After each step it gave me a one-line summary and the
exact commands, with specific paths rather than `git add .`, so `.env` and `.private/` could never be included. I
checked `git status` before each commit. Sometimes I committed several finished steps together, so a commit can hold
more than one step. Where I overruled or corrected the AI, it's in section 5.
