-- Bookhound schema. One database holds the catalogue, the text, the vectors, the reader state and the telemetry.
-- Safe to run repeatedly.
CREATE EXTENSION IF NOT EXISTS vector;

-- The embedding contract. One row, checked at startup by the AI service.
-- Mixing models or dimensions silently destroys retrieval, so it is a hard failure instead.
CREATE TABLE IF NOT EXISTS embedding_profile (
  only_row boolean PRIMARY KEY DEFAULT true CHECK (only_row),
  model    text NOT NULL,
  dims     int  NOT NULL
);

-- A collection is a top-level folder of the library. It carries the two rules search must never break:
-- who may see it, and whether AI may process it. Both are enforced inside the retrieval SQL.
CREATE TABLE IF NOT EXISTS collections (
  name       text PRIMARY KEY,
  members    text[] NOT NULL DEFAULT '{}',   -- empty means every allowed user
  ai_enabled boolean NOT NULL DEFAULT true   -- false: keyword search only, no vectors, no model ever sees it
);

CREATE TABLE IF NOT EXISTS documents (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  sha256        text NOT NULL UNIQUE,            -- identity is content, not path
  path          text NOT NULL,
  collection    text NOT NULL REFERENCES collections ON UPDATE CASCADE,
  file_ext      text NOT NULL,
  file_size     bigint NOT NULL,
  mtime         double precision NOT NULL,
  -- identity, read from the first three pages
  doc_type      text NOT NULL DEFAULT 'other'
                CHECK (doc_type IN ('book','paper','article','report','slides','email','other')),
  type_source   text NOT NULL DEFAULT 'none' CHECK (type_source IN ('none','rules','decision','vision','user')),
  type_confidence real NOT NULL DEFAULT 0,
  type_evidence jsonb NOT NULL DEFAULT '{}',     -- the signals behind the decision, shown in the UI
  title         text NOT NULL,
  authors       text[] NOT NULL DEFAULT '{}',
  year          int,
  publisher     text,
  identifiers   jsonb NOT NULL DEFAULT '{}',     -- isbn, arxiv, doi
  summary       text,
  topics        text[] NOT NULL DEFAULT '{}',
  outline       jsonb NOT NULL DEFAULT '[]',     -- [{level,title,page}]
  page_count    int NOT NULL DEFAULT 0,
  front_embedding halfvec(1024),                 -- one vector per document, used by library search and recommendations
  -- pipeline state
  stage         text NOT NULL DEFAULT 'added'
                CHECK (stage IN ('added','identified','extracted','ready','failed')),
  failed_stage  text,
  priority      int NOT NULL DEFAULT 0,
  attempts      int NOT NULL DEFAULT 0,
  error         text,
  lease_until   timestamptz,
  extractor     text,
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now(),
  fts tsvector GENERATED ALWAYS AS (
    setweight(to_tsvector('english', title), 'A') ||
    setweight(to_tsvector('english', coalesce(summary,'')), 'B')) STORED
);
CREATE INDEX IF NOT EXISTS documents_queue ON documents (stage, priority DESC, id);
CREATE INDEX IF NOT EXISTS documents_fts ON documents USING gin (fts);
CREATE INDEX IF NOT EXISTS documents_topics ON documents USING gin (topics);
CREATE INDEX IF NOT EXISTS documents_type ON documents (doc_type, id DESC);
CREATE INDEX IF NOT EXISTS documents_collection ON documents (collection);
CREATE INDEX IF NOT EXISTS documents_path ON documents (path);

CREATE TABLE IF NOT EXISTS pages (
  document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
  page_no     int NOT NULL,
  text        text NOT NULL,
  PRIMARY KEY (document_id, page_no)
);

-- A chunk never crosses a page, so every citation resolves to exactly one page.
CREATE TABLE IF NOT EXISTS chunks (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
  page_no     int NOT NULL,
  seq         int NOT NULL,
  section     text NOT NULL DEFAULT '',
  text        text NOT NULL,
  tokens      int NOT NULL,
  embedding   halfvec(1024),
  fts tsvector GENERATED ALWAYS AS (
    -- 'CV-2026-00417' would otherwise be read as the negative numbers -2026 and -00417, and typing it with spaces would miss it.
    setweight(to_tsvector('english', section), 'A') ||
    setweight(to_tsvector('english', regexp_replace(text, '([[:alnum:]])-(?=[[:digit:]])', '\1 ', 'g')), 'B')) STORED,
  UNIQUE (document_id, seq)
);
CREATE INDEX IF NOT EXISTS chunks_fts ON chunks USING gin (fts);
-- HNSW indexes are built by `bookhound build-search-index`, after the bulk load.

-- Reader state
CREATE TABLE IF NOT EXISTS annotations (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id     text NOT NULL,
  document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
  kind        text NOT NULL CHECK (kind IN ('highlight','bookmark')),
  page_no     int NOT NULL,
  quote       text NOT NULL DEFAULT '',
  note        text NOT NULL DEFAULT '',
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS annotations_doc ON annotations (user_id, document_id);

-- Behaviour log, the training data for the recommender.
CREATE TABLE IF NOT EXISTS events (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id     text NOT NULL,
  document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
  kind        text NOT NULL CHECK (kind IN ('impression','open','read','highlight','cited')),
  page_no     int,
  source      text,                               -- where it came from: home, search, similar, answer
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS events_user ON events (user_id, created_at DESC);

-- Telemetry
CREATE TABLE IF NOT EXISTS agent_runs (
  id          uuid PRIMARY KEY,
  user_id     text NOT NULL,
  question    text NOT NULL,
  scope_document_id bigint REFERENCES documents ON DELETE SET NULL,
  answer      text,
  sources     jsonb NOT NULL DEFAULT '[]',
  steps       jsonb NOT NULL DEFAULT '[]',
  checks      jsonb NOT NULL DEFAULT '{}',
  latency_ms  int,
  feedback    int,
  created_at  timestamptz NOT NULL DEFAULT now()
);
-- One row per search. Click position is what turns usage into a relevance signal.
CREATE TABLE IF NOT EXISTS searches (
  id          uuid PRIMARY KEY,
  user_id     text NOT NULL,
  query       text NOT NULL,
  mode        text NOT NULL,
  results     int NOT NULL,
  latency_ms  int NOT NULL,
  clicked_rank int,
  clicked_document_id bigint REFERENCES documents ON DELETE SET NULL,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS searches_time ON searches (created_at DESC);
CREATE TABLE IF NOT EXISTS model_calls (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  run_id      uuid,
  purpose     text NOT NULL,                      -- plan, reflect, write, verify, identify, embed
  model       text NOT NULL,
  input_tokens  int NOT NULL DEFAULT 0,
  output_tokens int NOT NULL DEFAULT 0,
  latency_ms  int NOT NULL,
  ok          boolean NOT NULL DEFAULT true,
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS model_calls_time ON model_calls (created_at DESC);
CREATE TABLE IF NOT EXISTS eval_runs (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  suite       text NOT NULL,
  config      jsonb NOT NULL,
  metrics     jsonb NOT NULL,
  failures    jsonb NOT NULL DEFAULT '[]',
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- Every typed decision with its probability, and the answer that was finally used.
-- Escalated rows are labelled data: they pair the decision model's probability with the LLM's verdict.
CREATE TABLE IF NOT EXISTS decisions (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  run_id      uuid,
  kind        text NOT NULL,                      -- support, sufficient, doc_type
  model       text NOT NULL,
  subject     text NOT NULL,
  probability real NOT NULL,
  accepted    boolean NOT NULL,                   -- false means it was escalated
  final       boolean,                            -- what the pipeline ended up using
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- "Why can't I find my document?" Each report names the first stage that lost the document.
-- Counted by cause it is a roadmap. Replayed after a release it is the evidence that search got better.
CREATE TABLE IF NOT EXISTS search_reports (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id     text NOT NULL,
  query       text NOT NULL,
  looking_for text NOT NULL,
  document_id bigint REFERENCES documents ON DELETE SET NULL,
  cause       text NOT NULL,
  rank        int,                                -- position at the time of the report
  fixed_at    timestamptz,
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- Folders the worker watches. Added in the app, or once from LIBRARY_DIR.
CREATE TABLE IF NOT EXISTS folders (
  path        text PRIMARY KEY,
  label       text NOT NULL,                      -- '' keeps subfolder names as they are, used for LIBRARY_DIR
  status      text NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting','scanning','watching','missing')),
  files       int NOT NULL DEFAULT 0,             -- supported files seen in the last scan, updated while it runs
  scanned_at  timestamptz,
  created_at  timestamptz NOT NULL DEFAULT now()
);
-- Small pieces of shared state: whether processing is paused, and what the worker is doing.
CREATE TABLE IF NOT EXISTS app_state (
  key   text PRIMARY KEY,
  value jsonb NOT NULL
);

-- Accounts. Who someone is comes from Tailscale or the desktop app. This adds a name, a picture and an optional password.
CREATE TABLE IF NOT EXISTS accounts (
  user_id     text PRIMARY KEY,
  name        text NOT NULL DEFAULT '',
  photo       bytea,                              -- a small JPEG
  password    text,                               -- scrypt, 'salt:hash'. NULL means no sign-in is asked for
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS sessions (
  token       text PRIMARY KEY,                   -- SHA-256 of the cookie, so a copy of the database can not sign in
  user_id     text NOT NULL REFERENCES accounts ON DELETE CASCADE,
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- A notebook is a reader's own selection of documents. Search and questions can be limited to it.
CREATE TABLE IF NOT EXISTS notebooks (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id     text NOT NULL,
  name        text NOT NULL,
  description text NOT NULL DEFAULT '',
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS notebooks_user ON notebooks (user_id, created_at DESC);
CREATE TABLE IF NOT EXISTS notebook_documents (
  notebook_id bigint NOT NULL REFERENCES notebooks ON DELETE CASCADE,
  document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
  added_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (notebook_id, document_id)
);

-- Added in 0.3. A follow-up shares the thread of the first question.
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS thread_id uuid;
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS notebook_id bigint REFERENCES notebooks ON DELETE SET NULL;
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS pinned boolean NOT NULL DEFAULT false;
ALTER TABLE searches ADD COLUMN IF NOT EXISTS notebook_id bigint REFERENCES notebooks ON DELETE SET NULL;
ALTER TABLE searches ADD COLUMN IF NOT EXISTS pinned boolean NOT NULL DEFAULT false;
CREATE INDEX IF NOT EXISTS agent_runs_user ON agent_runs (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS searches_user ON searches (user_id, created_at DESC);

-- Where a reader is with a document. Progress itself comes from the 'read' events, so this holds only what they decided.
CREATE TABLE IF NOT EXISTS reading_marks (
  user_id     text NOT NULL,
  document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
  mark        text NOT NULL CHECK (mark IN ('want','finished')),
  marked_at   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, document_id)
);
-- A reader's own collections. A document can be in several. The collections table above is about folders and permissions.
CREATE TABLE IF NOT EXISTS tags (
  user_id     text NOT NULL,
  tag         text NOT NULL,
  document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
  added_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, tag, document_id)
);
CREATE INDEX IF NOT EXISTS tags_document ON tags (document_id, user_id);

-- Clicks. Every press of a link or button in the app, as ids and codes. Never a title, a passage or what someone typed.
-- The events table above holds what a click led to: a document opened, a page read. docs/ARCHITECTURE.md, "Clicks", has the flow.
CREATE TABLE IF NOT EXISTS clicks (
  user_id     text NOT NULL,
  id          uuid NOT NULL,                      -- made in the browser, so a click that arrives twice is stored once
  n           bigint GENERATED ALWAYS AS IDENTITY, -- order of arrival, the bookmark of the live view
  version     smallint NOT NULL DEFAULT 1,
  session_id  uuid NOT NULL,                      -- one tab, until it is quiet for 30 minutes
  seq         int NOT NULL,                       -- order inside the session, whatever order the batches arrive in
  name        text NOT NULL,                      -- document.click, page.click, link.click, button.click
  surface     text NOT NULL,                      -- the list or page it was in: search, next, shelf.new, menu
  target      text,                               -- a route such as /notebooks/:id, or the code of a button
  position    int,                                -- place in that list, from 1. Without it position bias can not be corrected later
  document_id bigint REFERENCES documents ON DELETE CASCADE,
  page_no     int,
  search_id   uuid REFERENCES searches ON DELETE SET NULL,
  clicked_at  timestamptz NOT NULL,
  received_at timestamptz NOT NULL,
  PRIMARY KEY (user_id, id)
);
CREATE INDEX IF NOT EXISTS clicks_recent ON clicks (user_id, n DESC);
CREATE INDEX IF NOT EXISTS clicks_document ON clicks (document_id, user_id);
CREATE INDEX IF NOT EXISTS clicks_search ON clicks (search_id) WHERE search_id IS NOT NULL;

-- A reader can turn recording off, and can delete what was recorded. A click received before the deletion is refused if it arrives late.
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS record_activity boolean NOT NULL DEFAULT true;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS activity_cleared_at timestamptz;
-- The switch is checked here because three programs write these tables, and the next one could forget.
CREATE OR REPLACE FUNCTION recording_is_on() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM accounts a WHERE a.user_id = NEW.user_id AND NOT a.record_activity) THEN RETURN NULL; END IF;
  RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER clicks_recording BEFORE INSERT ON clicks FOR EACH ROW EXECUTE FUNCTION recording_is_on();
-- 'read' is kept, because it is the reader's place in the book and not only a trace of what they did.
CREATE OR REPLACE TRIGGER events_recording BEFORE INSERT ON events FOR EACH ROW WHEN (NEW.kind <> 'read') EXECUTE FUNCTION recording_is_on();

-- What one reader keeps coming back to, halved every 7 days. The caller joins documents with the permission rule.
-- Each kind of signal counts once per document and day, so neither a long sitting nor repeated clicking decides the list.
-- Clicks in the two lists this feeds are left out. Otherwise a document would trend because it was shown as trending.
CREATE OR REPLACE FUNCTION trending(reader text, asof timestamptz DEFAULT now())
RETURNS TABLE (document_id bigint, score double precision, this_week int, week_before int) LANGUAGE sql STABLE AS $$
  WITH signals AS (
    SELECT c.document_id, 1.0 AS weight, max(c.clicked_at) AS at FROM clicks c
    WHERE c.user_id = reader AND c.name IN ('document.click', 'page.click') AND c.document_id IS NOT NULL AND c.surface NOT IN ('next', 'trending')
      AND c.clicked_at <= asof AND c.clicked_at > asof - interval '60 days' GROUP BY c.document_id, c.clicked_at::date
    UNION ALL
    SELECT e.document_id, CASE e.kind WHEN 'read' THEN 2.0 ELSE 3.0 END, max(e.created_at) FROM events e
    WHERE e.user_id = reader AND e.kind IN ('read', 'highlight') AND e.created_at <= asof AND e.created_at > asof - interval '60 days'
    GROUP BY e.document_id, e.kind, e.created_at::date)
  SELECT s.document_id, sum(s.weight * power(0.5, extract(epoch FROM asof - s.at) / 86400 / 7))::double precision,
         (count(DISTINCT s.at::date) FILTER (WHERE s.at > asof - interval '7 days'))::int,
         (count(DISTINCT s.at::date) FILTER (WHERE s.at <= asof - interval '7 days' AND s.at > asof - interval '14 days'))::int
  FROM signals s GROUP BY 1
$$;

-- A reader's own verdict on an answer they got. Pass or fail and the first step that went wrong, never a mark out of ten.
-- `note` is free text written while reading. `mode` is the name it gets later, when similar notes are grouped.
CREATE TABLE IF NOT EXISTS reviews (
  run_id      uuid PRIMARY KEY REFERENCES agent_runs ON DELETE CASCADE,
  good        boolean NOT NULL,
  step        text CHECK (step IN ('library', 'plan', 'act', 'reflect', 'write', 'verify')),
  note        text NOT NULL DEFAULT '',
  mode        text,
  reviewed_at timestamptz NOT NULL DEFAULT now(),
  CHECK (NOT good OR (step IS NULL AND mode IS NULL))
);
