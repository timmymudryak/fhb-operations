-- Install as database administrator into a dedicated database.
BEGIN;
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fhb_brain_reader') THEN
    CREATE ROLE fhb_brain_reader NOLOGIN;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fhb_brain_writer') THEN
    CREATE ROLE fhb_brain_writer NOLOGIN;
  END IF;
END
$$;
CREATE SCHEMA IF NOT EXISTS fhb_brain;
REVOKE ALL ON SCHEMA fhb_brain FROM PUBLIC;
SET LOCAL search_path = pg_catalog, fhb_brain, public;

-- Append-only source receipts. Search index only covers evidence-bearing fields.
CREATE TABLE IF NOT EXISTS fhb_brain.receipts (
  key text NOT NULL CHECK (length(key) BETWEEN 1 AND 512),
  revision bigint NOT NULL CHECK (revision > 0),
  namespace text NOT NULL,
  doc jsonb NOT NULL,
  sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  captured_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  tombstone boolean NOT NULL DEFAULT false,
  lead_id uuid GENERATED ALWAYS AS ((doc->>'lead_id')::uuid) STORED,
  lexical public.vector(256) NOT NULL,
  words tsvector GENERATED ALWAYS AS (
    setweight(to_tsvector('pg_catalog.english', doc->>'title'), 'A') ||
    setweight(to_tsvector('pg_catalog.english', (doc->'tags')::text), 'B') ||
    setweight(to_tsvector('pg_catalog.english', doc->>'body'), 'C')
  ) STORED,
  PRIMARY KEY (key, revision),
  CHECK (doc ?& ARRAY['key','kind','title','body','tags','source','as_of','status']),
  CHECK (doc->>'key' = key),
  CHECK (doc->>'status' IN ('verified','pending','rejected','superseded')),
  CHECK (doc->>'kind' IN ('rule','playbook','decision','deal','evidence','example','correction','outcome')),
  CHECK ((doc->>'kind') NOT IN ('deal','outcome') OR lead_id IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS fhb_brain.heads (
  key text PRIMARY KEY,
  revision bigint NOT NULL,
  FOREIGN KEY (key, revision) REFERENCES fhb_brain.receipts(key, revision)
);
CREATE INDEX IF NOT EXISTS receipts_lead ON fhb_brain.receipts(lead_id);
CREATE INDEX IF NOT EXISTS receipts_namespace ON fhb_brain.receipts(namespace);
CREATE INDEX IF NOT EXISTS receipts_words ON fhb_brain.receipts USING gin(words);
-- Explicit transaction-local scope. Empty or missing scope permits only general items.
-- Application authentication must authorize the requested lead before setting scope.
CREATE OR REPLACE VIEW fhb_brain.visible WITH (security_barrier=true) AS
  SELECT r.key, r.revision, r.doc, r.sha256, r.words, r.lexical, r.lead_id
  FROM fhb_brain.receipts r JOIN fhb_brain.heads h USING(key,revision)
  WHERE NOT r.tombstone AND r.doc->>'status' = 'verified'
    AND (r.lead_id IS NULL OR r.lead_id = NULLIF(current_setting('fhb_brain.scope',true),'')::uuid);

REVOKE ALL ON ALL TABLES IN SCHEMA fhb_brain FROM PUBLIC;
GRANT USAGE ON SCHEMA fhb_brain TO fhb_brain_reader, fhb_brain_writer;
GRANT SELECT ON fhb_brain.visible TO fhb_brain_reader, fhb_brain_writer;
GRANT SELECT, INSERT ON fhb_brain.receipts TO fhb_brain_writer;
GRANT SELECT, INSERT, UPDATE(revision) ON fhb_brain.heads TO fhb_brain_writer;
COMMIT;
