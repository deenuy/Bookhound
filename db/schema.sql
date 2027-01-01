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
ALTER TABLE documents ADD COLUMN IF NOT EXISTS read_version int;                       -- READ_VERSION in passages.py when its pages were read and split
ALTER TABLE documents ADD COLUMN IF NOT EXISTS faults text[] NOT NULL DEFAULT '{}';     -- what the check at the end of ingestion found missing
-- What made what, written by the step that makes it. NULL is not known: not made yet, or made before these columns existed.
-- What read the pages is in extractor, as 'vision:' and the name of the model.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS cover_kind text CHECK (cover_kind IN ('own','drawn'));  -- the document's own cover, or one that Bookhound drew
ALTER TABLE documents ADD COLUMN IF NOT EXISTS catalogue_model text;                   -- the models that helped with the catalogue entry. '' means rules alone
ALTER TABLE documents ADD COLUMN IF NOT EXISTS embed_model text;                       -- the model behind its vectors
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

-- Thumbs up or down on an answer, pressed while reading it. One row for each answer and reader, and a changed mind replaces it.
-- `agent_runs.feedback` holds the same verdict as 1 or -1, written in the same statement. Taking a vote back removes the row.
CREATE TABLE IF NOT EXISTS answer_feedback (
  run_id      uuid NOT NULL REFERENCES agent_runs ON DELETE CASCADE,
  user_id     text NOT NULL,
  page        text NOT NULL CHECK (page IN ('ask', 'reader')), -- the Ask page, or the panel beside an open book
  workflow    text NOT NULL,                      -- the LangGraph workflow that wrote the answer, by its trace name: ask
  good        boolean NOT NULL,
  reasons     text[] NOT NULL DEFAULT '{}' CHECK (reasons <@ ARRAY['out_of_date', 'inaccurate', 'wrong_sources', 'too_long', 'too_short']),
  comment     text NOT NULL DEFAULT '' CHECK (char_length(comment) <= 1000), -- the reader's own words. They stay in this table
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (run_id, user_id),
  CHECK (NOT good OR (reasons = '{}' AND comment = ''))
);

-- Notifications. One row for each thing the reader is told about, with ids and codes only: the text is made when it is read,
-- so a title the reader may no longer open is never written into a message. Uploads share one row per batch.
CREATE TABLE IF NOT EXISTS notices (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id      text NOT NULL,
  kind         text NOT NULL CHECK (kind IN ('upload','reminder','digest','import','stalled','paused','failures','disk')),
  dedupe_key   text NOT NULL,                      -- the same event twice gives the same key, and the second insert does nothing
  document_id  bigint REFERENCES documents ON DELETE SET NULL,
  facts        jsonb NOT NULL DEFAULT '{}',        -- counts, codes and times. Never a title or a file name
  sealed       boolean NOT NULL DEFAULT true,      -- an upload batch is open until the browser says it has sent the last file
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now(), -- moves on every change, so a live view can ask only for what is new
  read_at      timestamptz,
  dismissed_at timestamptz,
  UNIQUE (user_id, dedupe_key)
);
CREATE INDEX IF NOT EXISTS notices_updated ON notices (user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS notices_unread ON notices (user_id) WHERE read_at IS NULL AND dismissed_at IS NULL;

-- One row for each file in an upload batch. The state follows the document by its content hash, so a file is
-- followed from the moment it arrives until the library has it, or has refused it.
CREATE TABLE IF NOT EXISTS upload_files (
  notice_id   bigint NOT NULL REFERENCES notices ON DELETE CASCADE,
  n           int NOT NULL,                        -- place in the batch, as the browser counted it
  name        text NOT NULL,                       -- the reader's own file name, shown only to them
  sha256      text NOT NULL,
  state       text NOT NULL DEFAULT 'received' CHECK (state IN ('received','queued','processing','ready','already','failed')),
  reason      text,                                -- why it failed, as a short code the interface explains
  document_id bigint REFERENCES documents ON DELETE SET NULL,
  received_at timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (notice_id, n)
);
CREATE INDEX IF NOT EXISTS upload_files_open ON upload_files (sha256) WHERE state IN ('received','queued','processing');
CREATE INDEX IF NOT EXISTS upload_files_document ON upload_files (document_id) WHERE document_id IS NOT NULL;

-- A reminder to read one book. The time is kept as the reader chose it, in their own zone, so that a daily
-- reminder stays at the same clock time across daylight saving changes. due_at is the next time it is owed.
CREATE TABLE IF NOT EXISTS reminders (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id     text NOT NULL,
  document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
  repeat      text NOT NULL DEFAULT 'once' CHECK (repeat IN ('once','daily','weekdays','weekly')),
  local_time  time NOT NULL,
  zone        text NOT NULL,
  due_at      timestamptz NOT NULL,
  status      text NOT NULL DEFAULT 'active' CHECK (status IN ('active','done','cancelled')),
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);
-- One active reminder for each book and reader. Setting a new one replaces the old.
CREATE UNIQUE INDEX IF NOT EXISTS reminders_one_active ON reminders (user_id, document_id) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS reminders_due ON reminders (due_at) WHERE status = 'active';

-- Which kinds of notice a reader wants, quiet hours and the digest time. Missing keys mean the default.
CREATE TABLE IF NOT EXISTS notification_prefs (
  user_id    text PRIMARY KEY,
  prefs      jsonb NOT NULL DEFAULT '{}',
  updated_at timestamptz NOT NULL DEFAULT now()
);

-- Moves the notices of these files to the state their documents have reached. Called in the same transaction as the change.
CREATE OR REPLACE FUNCTION upload_touch(ids bigint[]) RETURNS void LANGUAGE sql AS $$
  UPDATE notices n SET updated_at = now(),
    -- A batch that is finished is unread again, so the reader sees the summary. Progress alone does not unread it.
    read_at = CASE WHEN n.sealed AND NOT EXISTS (SELECT 1 FROM upload_files f WHERE f.notice_id = n.id AND f.state IN ('received','queued','processing')) THEN NULL ELSE n.read_at END
  WHERE n.id = ANY(ids)
$$;

-- The library already holds this content, so the file is not added again. If the reader may not open that copy,
-- the file is failed, never "already in your library", because that would confirm the copy exists. A copy that
-- failed in the library fails the same way, with the same reason, so the reader is not told it is there and fine.
CREATE OR REPLACE FUNCTION upload_duplicate(content text, kept bigint) RETURNS int LANGUAGE plpgsql AS $$
DECLARE
  touched bigint[];
  moved int;
BEGIN
  BEGIN
    WITH kept_doc AS (SELECT d.stage, d.failed_stage FROM documents d WHERE d.id = kept),
    open AS (
      SELECT f.notice_id, f.n, nt.user_id,
             EXISTS (SELECT 1 FROM documents d JOIN collections c ON c.name = d.collection
                     WHERE d.id = kept AND (c.members = '{}' OR nt.user_id = ANY(c.members))) AS visible,
             (SELECT k.stage FROM kept_doc k) AS stage, (SELECT k.failed_stage FROM kept_doc k) AS failed_stage
      FROM upload_files f JOIN notices nt ON nt.id = f.notice_id
      WHERE f.sha256 = content AND f.state IN ('received','queued','processing')),
    done AS (
      UPDATE upload_files f SET state = CASE WHEN o.stage = 'failed' THEN 'failed' WHEN o.visible THEN 'already' ELSE 'failed' END,
             reason = CASE WHEN o.stage = 'failed' THEN coalesce(o.failed_stage, 'other') WHEN o.visible THEN NULL ELSE 'not_added' END,
             document_id = CASE WHEN o.stage <> 'failed' AND o.visible THEN kept END, updated_at = now()
      FROM open o WHERE f.notice_id = o.notice_id AND f.n = o.n RETURNING f.notice_id)
    SELECT coalesce(array_agg(DISTINCT notice_id), '{}'), count(*)::int INTO touched, moved FROM done;
    PERFORM upload_touch(touched);
    RETURN moved;
  EXCEPTION WHEN OTHERS THEN
    RAISE WARNING 'upload notice not updated: %', SQLERRM;  -- a notification must never stop the library
    RETURN 0;
  END;
END $$;

-- Follows each document through the pipeline. Runs inside the transaction that changed the document, so the
-- file list can not disagree with the library, and a crash can not leave one behind without the other.
CREATE OR REPLACE FUNCTION upload_outcome() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  touched bigint[];
BEGIN
  BEGIN
    IF TG_OP = 'DELETE' THEN
      -- A copy set aside as a duplicate is the same book as the one kept. Anything else was removed from the library.
      WITH done AS (
        UPDATE upload_files f SET document_id = NULL, updated_at = now(),
               state = CASE WHEN EXISTS (SELECT 1 FROM documents d WHERE d.sha256 = OLD.sha256 AND d.id <> OLD.id) THEN 'already' ELSE 'failed' END,
               reason = CASE WHEN EXISTS (SELECT 1 FROM documents d WHERE d.sha256 = OLD.sha256 AND d.id <> OLD.id) THEN NULL ELSE 'removed' END
        WHERE f.document_id = OLD.id AND f.state IN ('received','queued','processing') RETURNING f.notice_id)
      SELECT coalesce(array_agg(DISTINCT notice_id), '{}') INTO touched FROM done;
    ELSE
      -- Every file with this content that is still open, or that failed for this document. The earliest one is the copy
      -- that was kept. The others are already in the library.
      WITH cand AS (
        SELECT f.notice_id, f.n, row_number() OVER (ORDER BY f.received_at, f.notice_id, f.n) AS rank
        FROM upload_files f
        WHERE f.sha256 = NEW.sha256 AND (f.state IN ('received','queued','processing') OR f.document_id = NEW.id)),
      done AS (
        UPDATE upload_files f SET document_id = NEW.id, updated_at = now(),
               state = CASE NEW.stage WHEN 'failed' THEN 'failed' WHEN 'ready' THEN CASE WHEN c.rank = 1 THEN 'ready' ELSE 'already' END
                                      WHEN 'added' THEN 'queued' ELSE 'processing' END,
               reason = CASE WHEN NEW.stage = 'failed' THEN coalesce(NEW.failed_stage, 'other') END
        FROM cand c WHERE f.notice_id = c.notice_id AND f.n = c.n RETURNING f.notice_id)
      SELECT coalesce(array_agg(DISTINCT notice_id), '{}') INTO touched FROM done;
    END IF;
    PERFORM upload_touch(touched);
  EXCEPTION WHEN OTHERS THEN
    RAISE WARNING 'upload notice not updated: %', SQLERRM;  -- the library keeps going whatever happens here
  END;
  RETURN NULL;
END $$;
CREATE OR REPLACE TRIGGER documents_upload_outcome AFTER INSERT OR DELETE OR UPDATE OF stage ON documents
  FOR EACH ROW EXECUTE FUNCTION upload_outcome();

-- A kind added later. The constraint is replaced rather than edited, so applying the schema again is safe.
ALTER TABLE notices DROP CONSTRAINT IF EXISTS notices_kind_check;
ALTER TABLE notices ADD CONSTRAINT notices_kind_check CHECK (kind IN ('upload','reminder','digest','import','stalled','paused','failures','disk','added'));

-- A book that is ready is announced to its readers once (announceBooks in notify-jobs.ts). A book that becomes ready is marked
-- false in the same write as its stage, so a crash can not lose it or announce it twice. NULL is a book that was ready before this
-- rule existed: it is marked true below, so it gives no notice, and so does a re-read of it later.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS announced boolean;
CREATE INDEX IF NOT EXISTS documents_announce ON documents (updated_at) WHERE announced = false;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS ready_at timestamptz;      -- when it could first be searched and asked. Reading it again does not change this
CREATE OR REPLACE FUNCTION documents_mark_ready() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.announced IS NULL THEN NEW.announced := false; END IF;
  NEW.ready_at := coalesce(NEW.ready_at, now());
  RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER documents_ready_mark BEFORE INSERT OR UPDATE OF stage ON documents
  FOR EACH ROW WHEN (NEW.stage = 'ready') EXECUTE FUNCTION documents_mark_ready();
UPDATE documents SET announced = true WHERE stage = 'ready' AND announced IS NULL;
UPDATE documents SET ready_at = updated_at WHERE stage = 'ready' AND ready_at IS NULL;   -- the best that is known about earlier books

-- A reader's profile. user_id is the key of everything a reader makes: questions, searches, clicks, notes and notices. It is
-- the login that Tailscale sends, an e-mail address, and it never changes, so another way to sign in must lead to the same user_id.
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS location text NOT NULL DEFAULT '';   -- as the reader wrote it. It is never looked up

-- Who a reader is at another sign-in service. Nothing writes here yet: Sign in with Google will. The service's own id for a
-- person is the key, because an e-mail address there can change. Many identities may lead to one account.
CREATE TABLE IF NOT EXISTS identities (
  provider    text NOT NULL,                      -- 'google'
  subject     text NOT NULL,                      -- the id that the service promises never to give to anyone else
  user_id     text NOT NULL REFERENCES accounts ON DELETE CASCADE,
  email       text NOT NULL DEFAULT '',           -- as the service last gave it, to show. Never used to find an account again
  created_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (provider, subject)
);
CREATE INDEX IF NOT EXISTS identities_user ON identities (user_id);

-- What a model costs, in US dollars for a million tokens, as the owner entered it. A new price is a new row with a later date, so
-- old calls keep the price of their time. A model that runs on the owner's own computers needs no price and costs nothing.
CREATE TABLE IF NOT EXISTS model_prices (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  model          text NOT NULL,                   -- the name in .env, exactly
  kind           text NOT NULL DEFAULT 'text' CHECK (kind IN ('text', 'embedding')),
  input_usd      numeric(12,6) NOT NULL CHECK (input_usd >= 0),
  cached_usd     numeric(12,6) NOT NULL CHECK (cached_usd >= 0),   -- input that the service had already seen
  output_usd     numeric(12,6) NOT NULL CHECK (output_usd >= 0),   -- thinking is billed as output
  source         text NOT NULL DEFAULT '',        -- the page the price was read from
  effective_from timestamptz NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (model, effective_from)
);
CREATE OR REPLACE FUNCTION call_cost(p model_prices, input_tokens bigint, cached_tokens bigint, output_tokens bigint) RETURNS numeric LANGUAGE sql IMMUTABLE AS $$
  SELECT ((input_tokens - cached_tokens) * p.input_usd + cached_tokens * p.cached_usd + output_tokens * p.output_usd) / 1000000
$$;
CREATE OR REPLACE FUNCTION price_at(name text, moment timestamptz) RETURNS SETOF model_prices LANGUAGE sql STABLE AS $$
  SELECT * FROM model_prices WHERE model = name AND effective_from <= moment ORDER BY effective_from DESC LIMIT 1
$$;

-- model_calls is the ledger of AI use: one row for each call, written where the call is made. Who and what for are stamped then and
-- never worked out later. The ids have no foreign key, so deleting a book or a question can not delete what it cost.
ALTER TABLE model_calls ADD COLUMN IF NOT EXISTS feature text;               -- ask, search, reading, recommend, online, eval, other
ALTER TABLE model_calls ADD COLUMN IF NOT EXISTS user_id text;               -- NULL is work that no reader asked for, such as reading a new book
ALTER TABLE model_calls ADD COLUMN IF NOT EXISTS cached_tokens int NOT NULL DEFAULT 0;    -- part of input_tokens
ALTER TABLE model_calls ADD COLUMN IF NOT EXISTS thinking_tokens int NOT NULL DEFAULT 0;  -- part of output_tokens
ALTER TABLE model_calls ADD COLUMN IF NOT EXISTS own boolean;                -- it ran on the owner's own computers. NULL is a call from before this column
ALTER TABLE model_calls ADD COLUMN IF NOT EXISTS price_id bigint;
ALTER TABLE model_calls ADD COLUMN IF NOT EXISTS cost_usd numeric(16,10);    -- NULL is not known, which is never the same as free
UPDATE model_calls m SET
  user_id = (SELECT a.user_id FROM agent_runs a WHERE a.id = m.run_id AND a.user_id <> 'eval'),
  feature = CASE WHEN EXISTS (SELECT 1 FROM agent_runs a WHERE a.id = m.run_id AND a.user_id = 'eval') THEN 'eval'
                 WHEN m.run_id IS NOT NULL OR m.purpose IN ('plan', 'reflect', 'write', 'verify', 'suggest') THEN 'ask'
                 WHEN m.purpose IN ('ocr', 'identify', 'embed') THEN 'reading' WHEN m.purpose = 'embed_query' THEN 'search' ELSE 'other' END
  WHERE feature IS NULL;

-- The browser that signed in, such as "Chrome on Mac", so that a reader can tell their devices apart. Empty for sessions from before this column.
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS device text NOT NULL DEFAULT '';

-- What two models and the code say about a finished answer, read later by the worker: ai/bookhound/evaluate.py. One row for each of the three and each version,
-- and the row of the code is also the place in the queue. A verdict that is missing stays missing, so none can be read as a pass.
CREATE TABLE IF NOT EXISTS evaluations (
  run_id      uuid NOT NULL REFERENCES agent_runs ON DELETE CASCADE,
  evaluator   text NOT NULL CHECK (evaluator IN ('code', 'analyst', 'judge')),
  version     text NOT NULL,                      -- prompt and model together. A new one is a new evaluator
  model       text NOT NULL DEFAULT '',           -- empty for code
  status      text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'done', 'failed', 'skipped')),
  verdicts    jsonb NOT NULL DEFAULT '{}',        -- {criterion: pass | fail | unclear}. Codes only
  failure     text,                               -- the kind of failure, from a fixed list
  step        text,                               -- the first step that went wrong
  chosen      text CHECK (chosen IN ('random', 'disagreement', 'unclear', 'author', 'thumb')), -- on the row of the code: why a person should read this answer
  why         text NOT NULL DEFAULT '',           -- the reason, in words. It can quote a book, so it stays in this table
  tries       int NOT NULL DEFAULT 1,
  lease_until timestamptz,
  latency_ms  int,
  created_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (run_id, evaluator, version),
  CHECK ((status = 'done') = (verdicts <> '{}'))
);
CREATE INDEX IF NOT EXISTS evaluations_time ON evaluations (created_at DESC);
-- Why the person was shown this answer. Rates about an evaluator use only the random ones, because the others were picked for being hard.
ALTER TABLE reviews ADD COLUMN IF NOT EXISTS chosen text NOT NULL DEFAULT 'reader' CHECK (chosen IN ('reader', 'random', 'disagreement', 'unclear', 'author', 'thumb'));

-- Scores on their way to Langfuse: ai/bookhound/outbox.py. Written together with what they say, and removed when they arrived. Codes and numbers only.
CREATE TABLE IF NOT EXISTS score_outbox (
  run_id   uuid NOT NULL REFERENCES agent_runs ON DELETE CASCADE,
  name     text NOT NULL,
  value    text NOT NULL,
  kind     text NOT NULL CHECK (kind IN ('BOOLEAN', 'NUMERIC', 'CATEGORICAL')),
  tries    int NOT NULL DEFAULT 0,
  next_try timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (run_id, name)
);

-- What made this answer: version of the app, prompts, models, settings of the search and a stamp of the library. ai/bookhound/provenance.py. Empty for older answers.
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS made_with jsonb NOT NULL DEFAULT '{}';
-- The answer in typed blocks, for the page. `answer` holds the same as text. Empty for answers from before there were blocks.
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS answer_blocks jsonb;
-- What the answer should have said, in the reader's words. The answer itself is never changed, and nothing takes this for the truth.
ALTER TABLE answer_feedback ADD COLUMN IF NOT EXISTS correction text NOT NULL DEFAULT '' CHECK (char_length(correction) <= 4000 AND (NOT good OR correction = ''));
-- The result of each question, [{question, passed: [..]}], so that two runs of the same questions can be compared one by one.
ALTER TABLE eval_runs ADD COLUMN IF NOT EXISTS cases jsonb NOT NULL DEFAULT '[]';
-- What the reader says the question asked for, a name from ai/bookhound/agent/kinds.py, and which authors or books it named, divided by a semicolon.
-- NULL is not said. An empty `named` is "nobody was named". The Quality page compares both with what Bookhound had decided.
ALTER TABLE reviews ADD COLUMN IF NOT EXISTS kind text;
ALTER TABLE reviews ADD COLUMN IF NOT EXISTS named text CHECK (char_length(named) <= 200);

-- One answer in five, always the same ones. A person is shown these and the evaluators read them, whatever they look like, so that rates from them are fair.
-- Here and not in the code, because the review page and the worker have to choose the same answers.
CREATE OR REPLACE FUNCTION in_random_share(run uuid) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$ SELECT ('x' || left(md5(run::text), 7))::bit(28)::int % 100 < 20 $$;

-- The same question again: its words in small letters, the book that was open, and the conversation when it was not the first question there, because "which are his?" means something else in each.
CREATE OR REPLACE FUNCTION question_key(question text, book bigint, thread uuid) RETURNS text LANGUAGE sql IMMUTABLE AS
  $$ SELECT trim(lower(regexp_replace(question, '[^[:alnum:]+#]+', ' ', 'g'))) || coalesce(' @' || book, '') || coalesce(' >' || thread, '') $$;
-- What a person decided about a question: a test question from now on, or not. Nothing else writes here, so a thumb can never make a test question.
-- A candidate has no row: it is a question with a vote or a review and without a decision (api/src/examples.ts), so a vote that is taken back takes it away.
-- An approved question stays when the conversation is deleted. Its pages are named by the file, which survives a new reading.
CREATE TABLE IF NOT EXISTS examples (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id      text NOT NULL,
  key          text NOT NULL,                     -- question_key of the answer it came from
  question     text NOT NULL CHECK (char_length(question) BETWEEN 1 AND 2000),
  status       text NOT NULL CHECK (status IN ('approved', 'rejected', 'duplicate', 'archived')),
  answerable   text CHECK (answerable IN ('yes', 'partly', 'no')), -- from this library
  book         text,                              -- the file that was open, and that the question is about
  pages        jsonb NOT NULL DEFAULT '[]',       -- the right ones: [{file, page, hash}]. hash is the passage, when the answer had it
  answer       text NOT NULL DEFAULT '' CHECK (char_length(answer) <= 4000), -- what a right answer says
  duplicate_of bigint REFERENCES examples,
  run_id       uuid REFERENCES agent_runs ON DELETE SET NULL,
  -- Fixed by the question, so nobody can move one. The results of held out questions are shown as totals only.
  half         text GENERATED ALWAYS AS (CASE WHEN ('x' || left(md5(key), 7))::bit(28)::int % 2 = 0 THEN 'tune' ELSE 'held_out' END) STORED,
  reviewed_by  text NOT NULL,
  reviewed_at  timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, key),
  CHECK (status <> 'approved' OR (answerable IS NOT NULL AND (answerable = 'no') = (pages = '[]'))),
  CHECK ((status = 'duplicate') = (duplicate_of IS NOT NULL))
);

-- Find books online: what a reader looked for, the last 30, with the books that were shown, so that a search can be opened again without asking the internet.
-- Only the reader sees them, and can remove them. The code is ai/bookhound/online/history.py.
CREATE TABLE IF NOT EXISTS online_searches (
  id         uuid PRIMARY KEY,
  user_id    text NOT NULL,
  query      text NOT NULL CHECK (char_length(query) BETWEEN 1 AND 200),
  books      jsonb NOT NULL DEFAULT '[]',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS online_searches_once ON online_searches (user_id, lower(query)); -- the same words again move it to the top
-- Books that are not in the library: opened from the results, or saved to buy later. `book` is what the sources said, as it was shown.
CREATE TABLE IF NOT EXISTS online_books (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id    text NOT NULL,
  key        text NOT NULL,                       -- main title and first surname, so that two searches lead to one entry
  book       jsonb NOT NULL,
  opened_at  timestamptz,
  saved_at   timestamptz,
  UNIQUE (user_id, key),
  CHECK (opened_at IS NOT NULL OR saved_at IS NOT NULL)
);

-- How a reader likes to be answered, typed by that reader. It is kept until the reader clears it, and nobody else sees it.
-- The code is ai/bookhound/agent/personal.py. An answer keeps only a fingerprint of it, in agent_runs.made_with.
CREATE TABLE IF NOT EXISTS reader_profiles (
  user_id    text PRIMARY KEY,
  profile    jsonb NOT NULL CHECK (jsonb_typeof(profile) = 'object' AND octet_length(profile::text) <= 8000),
  updated_at timestamptz NOT NULL DEFAULT now()
);

-- A reader's own stories for questions on personal experience, in four parts: situation, task, action and result. They are kept in the words of the reader until
-- the reader deletes them. No model reads them, and ai/ never opens this table. The code is api/src/coach.ts.
CREATE TABLE IF NOT EXISTS reader_stories (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id    text NOT NULL,
  title      text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 120),
  story      jsonb NOT NULL CHECK (jsonb_typeof(story) = 'object' AND octet_length(story::text) <= 12000),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS reader_stories_user ON reader_stories (user_id, updated_at DESC);

-- Questions of the interviewer that a reader wants to practise again. `points` are what the passages said, each with its documents and pages. They point at documents
-- without a foreign key, so that a row stays whole when a document is deleted, and the point is then no longer shown. api/src/spacing.ts sets the date.
CREATE TABLE IF NOT EXISTS practice_questions (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id    text NOT NULL,
  question   text NOT NULL CHECK (char_length(question) BETWEEN 1 AND 300),
  about      text NOT NULL DEFAULT '' CHECK (char_length(about) <= 4000),
  exercise   jsonb CHECK (exercise IS NULL OR (jsonb_typeof(exercise) = 'object' AND octet_length(exercise::text) <= 8000)),
  points     jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(points) = 'array' AND octet_length(points::text) <= 16000),
  marks      jsonb NOT NULL CHECK (jsonb_typeof(marks) = 'object' AND octet_length(marks::text) <= 2000),
  times      int NOT NULL DEFAULT 1 CHECK (times > 0),
  good       int NOT NULL DEFAULT 0 CHECK (good >= 0),
  due        date NOT NULL,
  marked_at  timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, question)
);
CREATE INDEX IF NOT EXISTS practice_questions_due ON practice_questions (user_id, due);

-- The record of each conversation with Ask Bookhound: ai/bookhound/record.py writes it and story.py reads it. Off until RECORD_CONVERSATIONS=on.
-- The questions and answers stay where they always were, in `agent_runs`, and tokens stay in `model_calls`. What follows is only what nobody kept before.
-- Every row belongs to one reader and goes when the conversation is deleted. No model ever reads these tables. docs/CONVERSATION-RECORD-GUIDE.md.
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS path text[];            -- the steps of the graph that ended, in order, written one by one, so that a crash shows how far it came
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS rewritten_query text;   -- the question as the planner made it stand alone. NULL when it is the same
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS first_words_ms int;     -- until the first words of an answer were sent to the page
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS error_code text;        -- a code from errors.py, STOPPED by the reader, or CUT_OFF by a crash
CREATE INDEX IF NOT EXISTS agent_runs_thread ON agent_runs (thread_id) WHERE thread_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS conversations (
  id              uuid PRIMARY KEY REFERENCES agent_runs ON DELETE CASCADE, -- its first question, which is what agent_runs.thread_id of the others says
  user_id         text NOT NULL,
  client          text NOT NULL CHECK (client IN ('ask_bookhound_app', 'mcp', 'other')), -- 'mcp' waits for a connector that can ask a whole question
  device          text NOT NULL DEFAULT '',       -- such as "Chrome on Mac"
  started_at      timestamptz NOT NULL,
  ended_at        timestamptz,                    -- a later question opens it again
  duration_s      numeric GENERATED ALWAYS AS (round(extract(epoch FROM ended_at - started_at), 1)) STORED,
  end_reason      text CHECK (end_reason IN ('user_closed', 'timeout', 'crash', 'engine_error')),
  -- What was running at the last question. Each turn has its own in agent_runs.made_with.
  app_version     text,
  commit_sha      text,
  llm_model       text,
  embedding_model text,
  reranker_model  text,
  prompt_version  text,
  config_hash     text,                           -- of everything in made_with apart from the library and who was asked
  library_snapshot_id text,                       -- provenance.library(): changes when a book is added, removed or read again
  test_run_id     bigint,                         -- eval_runs.id. Nothing writes it yet, because tests are not recorded
  CHECK ((ended_at IS NULL) = (end_reason IS NULL))
);
CREATE INDEX IF NOT EXISTS conversations_user ON conversations (user_id, started_at DESC);
CREATE INDEX IF NOT EXISTS conversations_open ON conversations (started_at) WHERE ended_at IS NULL;

-- One row for each search of the library during an answer. A search on the Search page has its row in `searches`.
CREATE TABLE IF NOT EXISTS retrievals (
  id            uuid PRIMARY KEY,
  run_id        uuid NOT NULL REFERENCES agent_runs ON DELETE CASCADE,
  user_id       text NOT NULL,
  query_text    text NOT NULL,
  target        text NOT NULL CHECK (target IN ('passages', 'documents')), -- documents: by title, author or subject
  search_type   text NOT NULL CHECK (search_type IN ('vector', 'keyword', 'hybrid')),
  top_k         int NOT NULL,
  filters       jsonb NOT NULL DEFAULT '{}',
  results_count int,                              -- NULL is a search that failed
  duration_ms   int NOT NULL,
  vector_ms     int,                              -- the part that pgvector took
  reranked      boolean NOT NULL DEFAULT false,
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS retrievals_run ON retrievals (run_id);
CREATE INDEX IF NOT EXISTS retrievals_user ON retrievals (user_id, created_at DESC);
-- Ids, places and scores. The title is read from the catalogue each time, so that a book the reader may no longer open is not named, and the text is in agent_runs.sources.
-- The ids have no foreign key: the row stays true when a book is removed or read again.
CREATE TABLE IF NOT EXISTS retrieved_chunks (
  retrieval_id     uuid NOT NULL REFERENCES retrievals ON DELETE CASCADE,
  rank             int NOT NULL,
  document_id      bigint NOT NULL,
  chunk_id         bigint,                        -- NULL when the search was for documents
  page             int,
  section          text NOT NULL DEFAULT '',
  similarity_score real,                          -- cosine. NULL when the passage was found by its words alone
  rerank_score     real,
  used_in_answer   boolean,                       -- cited. NULL until there is an answer
  PRIMARY KEY (retrieval_id, rank)
);
CREATE INDEX IF NOT EXISTS retrieved_chunks_document ON retrieved_chunks (document_id);

-- One row for each passage behind each statement of an answer. The words of the passage are in agent_runs.sources under the same number.
CREATE TABLE IF NOT EXISTS citations (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  run_id      uuid NOT NULL REFERENCES agent_runs ON DELETE CASCADE,
  user_id     text NOT NULL,
  n           int NOT NULL,                       -- the number of the source
  document_id bigint NOT NULL,
  chunk_id    bigint,                             -- NULL when a whole page was read
  page        int NOT NULL,
  statement   text NOT NULL,                      -- what the answer says there
  supported   boolean,                            -- by the check inside Ask. NULL when that check did not finish
  created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS citations_run ON citations (run_id);
CREATE INDEX IF NOT EXISTS citations_user ON citations (user_id, created_at DESC);

-- Calls of other apps to the MCP connector, which only reads. So it leaves each call as a small file and the worker writes the row (spool.py).
CREATE TABLE IF NOT EXISTS mcp_calls (
  id             uuid PRIMARY KEY,
  user_id        text NOT NULL,                   -- whose library was read: MCP_USER
  caller         text NOT NULL,                   -- the name of the project's credential in MCP_CLIENTS, or 'local'
  turn_id        text,                            -- of the calling app, as it sent them in _meta. NULL when it sent none
  trace_id       text,
  tool_name      text NOT NULL,
  args           jsonb NOT NULL DEFAULT '{}',
  result_summary jsonb NOT NULL DEFAULT '{}',     -- {count, documents: [{document_id, pages}]}. No title and no text
  status         text NOT NULL CHECK (status IN ('ok', 'refused', 'slow', 'failed')),
  duration_ms    int NOT NULL,
  created_at     timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS mcp_calls_user ON mcp_calls (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS mcp_calls_trace ON mcp_calls (trace_id) WHERE trace_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS mcp_calls_turn ON mcp_calls (turn_id) WHERE turn_id IS NOT NULL;

-- Everything that Bookhound itself sends to another computer, word for word, apart from the headers, which hold keys, and pictures, which are named by their size.
CREATE TABLE IF NOT EXISTS egress_log (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  run_id          uuid REFERENCES agent_runs ON DELETE CASCADE,
  user_id         text,                           -- NULL is work that no reader asked for
  destination     text NOT NULL CHECK (destination IN ('web_search', 'book_metadata_api', 'model_service', 'model_download', 'trace_service', 'security_advisories', 'other')),
  host            text NOT NULL,
  exact_text_sent text NOT NULL,
  allowed_by_rule text NOT NULL,                  -- the setting or the button that let it out
  query           text,                           -- what the reader typed, so that forgetting an online search also forgets this
  work_id         uuid,                           -- the question or the search it was sent for, as in model_calls.run_id
  created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS egress_log_run ON egress_log (run_id) WHERE run_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS egress_log_time ON egress_log (created_at DESC);
CREATE INDEX IF NOT EXISTS egress_log_work ON egress_log (work_id) WHERE work_id IS NOT NULL;
-- A search that is forgotten takes along what was sent for it. A row of `searches` is written after the search, so a foreign key can not do this.
CREATE OR REPLACE FUNCTION forget_what_was_sent() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  DELETE FROM egress_log WHERE work_id = OLD.id;
  RETURN NULL;
END $$;
CREATE OR REPLACE TRIGGER searches_forget_sent AFTER DELETE ON searches FOR EACH ROW EXECUTE FUNCTION forget_what_was_sent();

-- When Ask read or changed what it remembers about a reader. It points at the memory and never copies it, so a fact that was deleted is not kept here.
CREATE TABLE IF NOT EXISTS memory_changes (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  run_id     uuid REFERENCES agent_runs ON DELETE CASCADE, -- NULL: changed on a page of its own
  user_id    text NOT NULL,
  action     text NOT NULL CHECK (action IN ('read', 'add', 'update', 'delete')),
  store      text NOT NULL CHECK (store IN ('earlier_answers', 'preferences')),
  runs       uuid[] NOT NULL DEFAULT '{}',        -- the earlier questions that were read
  fields     text[] NOT NULL DEFAULT '{}',        -- the names of the preferences that were set
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS memory_changes_run ON memory_changes (run_id) WHERE run_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS memory_changes_user ON memory_changes (user_id, created_at DESC);

-- Why the same question can get another answer later. Title and collection are kept because the book may be gone, and the collection decides who may read the title.
CREATE TABLE IF NOT EXISTS library_events (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  event         text NOT NULL CHECK (event IN ('book_added', 'book_removed', 'reindexed', 'embedding_model_changed')),
  document_id   bigint,
  title         text,
  collection    text,
  index_version text NOT NULL,                    -- embedding model / version of the reader and splitter
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS library_events_time ON library_events (created_at DESC);

-- One sample at the end of each turn.
CREATE TABLE IF NOT EXISTS system_health (
  id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  conversation_id   uuid NOT NULL REFERENCES conversations ON DELETE CASCADE,
  run_id            uuid NOT NULL REFERENCES agent_runs ON DELETE CASCADE,
  sampled_at        timestamptz NOT NULL DEFAULT now(),
  cpu_pct           real,                         -- of the whole computer, over the turn
  gpu_pct           real,                         -- always NULL: macOS tells it to an administrator only
  ram_mb            int,                          -- in use on the whole computer
  ollama_queue      int,                          -- always NULL: Ollama does not tell it
  model_load_ms     int,                          -- always NULL: not part of the answers in the OpenAI format
  pgvector_query_ms int                           -- the slowest of the turn
);
CREATE INDEX IF NOT EXISTS system_health_conversation ON system_health (conversation_id);

-- Written when a conversation ends, and again when it goes on and ends later.
CREATE TABLE IF NOT EXISTS conversation_summary (
  conversation_id     uuid PRIMARY KEY REFERENCES conversations ON DELETE CASCADE,
  user_id             text NOT NULL,
  turns               int NOT NULL,               -- questions, each with its answer
  questions_answered  int NOT NULL,
  no_answer_count     int NOT NULL,
  latency_p50_ms      int,
  latency_p95_ms      int,
  latency_max_ms      int,
  retrievals_total    int NOT NULL,
  chunks_retrieved    int NOT NULL,
  chunks_used_pct     real,
  books_touched       jsonb NOT NULL,             -- [{document_id, count}], the most often found first
  avg_grounded_pct    real,
  unsupported_claims_total int NOT NULL,
  citations_total     int NOT NULL,
  errors              int NOT NULL,
  tokens_total        bigint NOT NULL,
  topics              jsonb NOT NULL,             -- of the books that were cited, from the catalogue
  summary_text        text NOT NULL,              -- made by code from the counts and the first question. No model writes it
  follow_ups          jsonb NOT NULL,             -- what Ask suggested last
  created_at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS conversation_summary_user ON conversation_summary (user_id, created_at DESC);

-- What can be worked out from agent_runs is a view, so that no number is kept twice.
CREATE OR REPLACE VIEW answer_quality AS
  SELECT r.id AS run_id, r.user_id, r.created_at,
         (100.0 * (r.checks->>'supported')::int / nullif((r.checks->>'claims')::int, 0))::real AS grounded_pct,
         CASE WHEN r.checks ? 'unsupported' THEN r.checks->'unsupported' ELSE '[]' END AS unsupported_claims,
         (SELECT count(*)::int FROM citations c WHERE c.run_id = r.id) AS citation_count,
         -- To ask back, to turn away what no book can answer and to mark a reply are not gaps in the library.
         NOT coalesce((r.checks->>'answered')::boolean, false) AND NOT coalesce((r.checks->>'asked_back')::boolean, false)
           AND r.checks->>'outside' IS NULL AND NOT coalesce((r.checks->>'marked')::boolean, false) AS no_answer,
         (SELECT (count(*) FILTER (WHERE v.value = 'pass'))::real / nullif(count(*) FILTER (WHERE v.value IN ('pass', 'fail')), 0)
          FROM evaluations e, jsonb_each_text(e.verdicts) v WHERE e.run_id = r.id AND e.evaluator = 'judge' AND e.status = 'done') AS judge_score -- the share of its criteria that pass
  FROM agent_runs r WHERE r.answer IS NOT NULL;

CREATE OR REPLACE VIEW turns AS
  WITH r AS (SELECT a.*, coalesce(a.thread_id, a.id) AS conversation_id, row_number() OVER (PARTITION BY coalesce(a.thread_id, a.id) ORDER BY a.created_at, a.id) AS place FROM agent_runs a)
  SELECT r.id AS run_id, r.conversation_id, r.user_id, (r.place * 2 - 1)::int AS seq, 'user' AS speaker, r.question AS text, r.created_at,
         r.checks->'labels'->>'answer_kind' AS intent, r.rewritten_query, NULL::bigint AS tokens_in, NULL::bigint AS tokens_out,
         NULL::real AS context_used_pct, NULL::boolean AS context_truncated, NULL::int AS time_to_first_token_ms, NULL::int AS total_latency_ms,
         NULL::text[] AS langgraph_path, NULL::text AS error_code, NULL::int AS retries, NULL::text AS user_feedback, replace(r.id::text, '-', '') AS trace_id
  FROM r
  UNION ALL
  SELECT r.id, r.conversation_id, r.user_id, (r.place * 2)::int, 'bookhound', r.answer, r.created_at + coalesce(r.latency_ms, 0) * interval '1 millisecond',
         r.checks->'labels'->>'answer_kind', NULL, m.tokens_in, m.tokens_out, NULL, NULL, r.first_words_ms, r.latency_ms, r.path, r.error_code, m.retries,
         CASE r.feedback WHEN 1 THEN 'up' WHEN -1 THEN 'down' END, replace(r.id::text, '-', '')
  FROM r LEFT JOIN LATERAL (SELECT sum(input_tokens) AS tokens_in, sum(output_tokens) AS tokens_out, count(*) FILTER (WHERE NOT ok)::int AS retries FROM model_calls WHERE run_id = r.id) m ON true;
CREATE INDEX IF NOT EXISTS model_calls_run ON model_calls (run_id) WHERE run_id IS NOT NULL;

-- Triggers, because several programs change the library. The services copy RECORD_CONVERSATIONS to app_state when they start, which is how a trigger knows.
CREATE OR REPLACE FUNCTION library_event() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  d documents;
  what text;
BEGIN
  BEGIN
    IF NOT coalesce((SELECT value = 'true' FROM app_state WHERE key = 'record_conversations'), false) THEN RETURN NULL; END IF;
    IF TG_TABLE_NAME = 'embedding_profile' THEN
      INSERT INTO library_events (event, index_version) VALUES ('embedding_model_changed', NEW.model || '/' || NEW.dims);
      RETURN NULL;
    END IF;
    IF TG_OP = 'DELETE' THEN
      d := OLD;
      what := CASE WHEN OLD.stage = 'ready' THEN 'book_removed' END;
    ELSIF NEW.stage = 'ready' AND OLD.stage <> 'ready' THEN
      d := NEW;
      what := CASE WHEN OLD.ready_at IS NULL THEN 'book_added' ELSE 'reindexed' END;
    END IF;
    IF what IS NOT NULL THEN
      INSERT INTO library_events (event, document_id, title, collection, index_version)
      VALUES (what, d.id, d.title, d.collection, coalesce(d.embed_model, 'words only') || '/' || coalesce(d.read_version::text, 'unknown'));
    END IF;
  EXCEPTION WHEN OTHERS THEN
    RAISE WARNING 'library event not recorded: %', SQLSTATE;  -- the library keeps going whatever happens here
  END;
  RETURN NULL;
END $$;
CREATE OR REPLACE TRIGGER documents_library_event AFTER DELETE OR UPDATE OF stage ON documents FOR EACH ROW EXECUTE FUNCTION library_event();
CREATE OR REPLACE TRIGGER embedding_library_event AFTER INSERT ON embedding_profile FOR EACH ROW EXECUTE FUNCTION library_event();
