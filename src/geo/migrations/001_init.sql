-- Every table has a natural key, so re-running any step updates rows instead of duplicating them.

-- ---------- runs ----------

CREATE TABLE runs (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    trigger         text NOT NULL CHECK (trigger IN ('schedule', 'manual', 'api', 'cli')),
    status          text NOT NULL CHECK (status IN ('running', 'succeeded', 'partial', 'failed')),
    started_at      timestamptz NOT NULL DEFAULT now(),
    heartbeat_at    timestamptz NOT NULL DEFAULT now(),
    finished_at     timestamptz,
    workflow_url    text
);

-- Two pipelines can never write at the same time.
CREATE UNIQUE INDEX runs_one_active ON runs ((true)) WHERE status = 'running';

CREATE TABLE run_steps (
    run_id          bigint NOT NULL REFERENCES runs (id) ON DELETE CASCADE,
    step            text NOT NULL,
    status          text NOT NULL CHECK (status IN ('running', 'succeeded', 'partial', 'failed', 'skipped')),
    started_at      timestamptz NOT NULL DEFAULT now(),
    finished_at     timestamptz,
    counts          jsonb NOT NULL DEFAULT '{}',
    errors          jsonb NOT NULL DEFAULT '[]',
    PRIMARY KEY (run_id, step)
);

-- Calls per service and day, checked before spending more of a free quota.
CREATE TABLE api_usage (
    day             date NOT NULL,
    service         text NOT NULL,
    calls           integer NOT NULL DEFAULT 0,
    units           integer NOT NULL DEFAULT 0,
    PRIMARY KEY (day, service)
);

-- ---------- signals ----------

CREATE TABLE videos (
    video_id          text PRIMARY KEY,
    source            text NOT NULL DEFAULT 'youtube',
    query             text NOT NULL,
    published_at      timestamptz,
    comments_disabled boolean NOT NULL DEFAULT false,
    first_run_id      bigint REFERENCES runs (id),
    last_checked_at   timestamptz
);

-- YouTube policy: comment text is refreshed or removed within 30 days. The row itself stays, so a
-- purged comment is never collected or counted twice. Author names are never stored.
CREATE TABLE comments (
    comment_id        text PRIMARY KEY,
    source            text NOT NULL DEFAULT 'youtube',
    video_id          text NOT NULL REFERENCES videos (video_id),
    url               text NOT NULL,
    body              text,
    published_at      timestamptz NOT NULL,
    like_count        integer,
    text_fetched_at   timestamptz NOT NULL DEFAULT now(),
    available         boolean NOT NULL DEFAULT true,
    extractor_version text,
    first_run_id      bigint REFERENCES runs (id)
);

CREATE INDEX comments_to_extract ON comments (extractor_version) WHERE body IS NOT NULL;
CREATE INDEX comments_text_age ON comments (text_fetched_at) WHERE body IS NOT NULL;

-- Group ids (shown as G-0001) are permanent: never reused and never renumbered.
CREATE TABLE question_groups (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    question          text NOT NULL,
    topic             text NOT NULL,
    anchor            real[] NOT NULL,
    embed_model       text NOT NULL,
    question_by_llm   boolean NOT NULL DEFAULT false,
    first_run_id      bigint REFERENCES runs (id),
    created_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE signals (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    comment_id        text NOT NULL REFERENCES comments (comment_id) ON DELETE CASCADE,
    position          smallint NOT NULL,
    kind              text NOT NULL CHECK (kind IN ('question', 'complaint', 'recommendation')),
    question          text NOT NULL,
    topic             text NOT NULL,
    brands            text[] NOT NULL DEFAULT '{}',
    ingredients       text[] NOT NULL DEFAULT '{}',
    group_id          bigint REFERENCES question_groups (id),
    match_method      text CHECK (match_method IN ('new', 'similar', 'judged')),
    match_score       real,
    first_run_id      bigint REFERENCES runs (id),
    UNIQUE (comment_id, position)
);

CREATE INDEX signals_group ON signals (group_id);

-- ---------- share of voice ----------

-- 'trend' measurements build the chart. 'check' measurements are same-day reruns that test stability.
CREATE TABLE sov_measurements (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id            bigint REFERENCES runs (id),
    run_date          date NOT NULL,
    kind              text NOT NULL CHECK (kind IN ('trend', 'check')),
    question_set      text NOT NULL,
    status            text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'complete')),
    created_at        timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX sov_one_trend_per_day ON sov_measurements (run_date) WHERE kind = 'trend';

-- Only successful answers are stored, so a missing row means "ask again" when a run resumes.
CREATE TABLE sov_answers (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    measurement_id    bigint NOT NULL REFERENCES sov_measurements (id) ON DELETE CASCADE,
    series            text NOT NULL,
    model             text NOT NULL,
    grounded          boolean NOT NULL,
    question_id       text NOT NULL,
    question          text NOT NULL,
    repeat            smallint NOT NULL,
    answer            text NOT NULL,
    created_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (measurement_id, series, question_id, repeat)
);

CREATE TABLE sov_mentions (
    answer_id         bigint NOT NULL REFERENCES sov_answers (id) ON DELETE CASCADE,
    brand             text NOT NULL,
    matched           text NOT NULL,
    PRIMARY KEY (answer_id, brand)
);

CREATE TABLE sov_citations (
    answer_id         bigint NOT NULL REFERENCES sov_answers (id) ON DELETE CASCADE,
    url               text NOT NULL,
    domain            text NOT NULL,
    cited             boolean NOT NULL,
    PRIMARY KEY (answer_id, url)
);

CREATE TABLE share_of_voice (
    run_date          date NOT NULL,
    model             text NOT NULL,
    brand             text NOT NULL,
    measurement_id    bigint NOT NULL REFERENCES sov_measurements (id) ON DELETE CASCADE,
    grounded          boolean NOT NULL,
    answers_mentioning integer NOT NULL,
    total_questions   integer NOT NULL,
    raw_mentions      integer NOT NULL,
    raw_answers       integer NOT NULL,
    stability         real,
    PRIMARY KEY (run_date, model, brand)
);

-- ---------- content ----------

CREATE TABLE opportunities (
    run_id            bigint NOT NULL REFERENCES runs (id) ON DELETE CASCADE,
    group_id          bigint NOT NULL REFERENCES question_groups (id),
    demand            real NOT NULL,
    relevance         real NOT NULL,
    ai_gap            real NOT NULL,
    score             real NOT NULL,
    suitable          boolean NOT NULL,
    reason            text NOT NULL,
    product_ids       text[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (run_id, group_id)
);

CREATE TABLE drafts (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    group_id          bigint NOT NULL REFERENCES question_groups (id),
    format            text NOT NULL CHECK (format IN ('faq', 'blog', 'comparison')),
    inputs_hash       text NOT NULL,
    title             text NOT NULL,
    body_md           text NOT NULL,
    status            text NOT NULL CHECK (status IN ('ready', 'blocked')),
    checks            jsonb NOT NULL DEFAULT '{}',
    model             text NOT NULL,
    run_id            bigint REFERENCES runs (id),
    created_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (group_id, format, inputs_hash)
);
