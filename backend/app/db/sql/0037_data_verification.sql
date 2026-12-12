-- ALIP v3: every value read from the papers is read once more by Claude (Opus, high effort) when all the files of an upload
-- have been read, a few at a time, and a wrong or doubled value is put right by itself (decision D-55, the user's instruction
-- of 12 December 2026: "apply opus high to verify after completion ... if wrong ... it should be corrected like duplicate
-- entries and wrong entries ... automatically ... 5 to 10 entries at a time").
-- Every change keeps the value as it was before it, so that it can be put back.
SET search_path = alip, public;

ALTER TABLE job DROP CONSTRAINT job_kind_check;
ALTER TABLE job ADD CONSTRAINT job_kind_check CHECK (kind IN ('pipeline','retally','reindex','export','seizure_check','charge_sheets','verify'));

ALTER TABLE llm_call DROP CONSTRAINT llm_call_purpose_check;
ALTER TABLE llm_call ADD CONSTRAINT llm_call_purpose_check
  CHECK (purpose IN ('read_page','classify_pages','extract_parts','seizure_items','seizure_check','seizure_locate','charge_sheets','verify'));

CREATE TABLE verify_run (
  id          bigserial PRIMARY KEY,
  case_id     int NOT NULL REFERENCES court_case ON DELETE CASCADE,
  job_id      bigint REFERENCES job ON DELETE SET NULL,
  scope       text NOT NULL CHECK (scope IN ('new', 'all')),     -- the files read since the last run, or every value of the case
  books       int[] NOT NULL DEFAULT '{}',
  status      text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
  model       text,
  stats       jsonb NOT NULL DEFAULT '{}',
  started_by  text NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz
);
CREATE INDEX ON verify_run (case_id, id DESC);

-- one verdict on one value
CREATE TABLE verification (
  id            bigserial PRIMARY KEY,
  run_id        bigint NOT NULL REFERENCES verify_run ON DELETE CASCADE,
  case_id       int NOT NULL REFERENCES court_case ON DELETE CASCADE,
  table_name    text NOT NULL,
  row_id        int NOT NULL,
  verdict       text NOT NULL CHECK (verdict IN ('correct', 'fixed', 'duplicate', 'wrong', 'refused')),
  reason        text,
  duplicate_of  int,
  before        jsonb,                                         -- the row as it was, with the rows that rested on it
  after         jsonb,                                         -- the fields that were changed
  proof         jsonb NOT NULL DEFAULT '[]',                   -- page and exact words for every changed field
  model         text,
  seen          text,                                          -- the value as it stood after the reading (md5 of the row)
  undone_by     text,
  undone_at     timestamptz,
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON verification (case_id, table_name, row_id);
CREATE INDEX ON verification (run_id);
