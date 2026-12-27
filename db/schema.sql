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
