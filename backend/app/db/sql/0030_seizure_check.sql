-- ALIP v3: the seizure item check by the office's rules R1-R9 (decision D-44, 7 December 2026).
--
-- The user's rules: every seized article that is not yet found is looked for in the actual documents (scanned or typed
-- pages, any form), and given exactly one of three positions: FOUND (the document itself, its identity fields agree),
-- MENTION ONLY (only named in a register, ledger, report or list), NOT FOUND (no document agrees; a document with a
-- different date is NOT FOUND and is shown as a "near miss"). What cannot be decided (an unreadable date, a doubtful
-- page) waits for a person.
--
-- A language model (Claude, high effort) reads the likely pages of the case for each article. What it says is FOUND is
-- checked again by exact rules before it counts: the quoted words must be on the cited page, a hard key of the article
-- (its cheque / contract / account / resolution number, its article mark, or its amount together with a party) must be
-- on the document, and the date rule must hold. Only then does the tally line become MATCHED, on pass 5.
--
-- Every check keeps its search record: what was looked for and which pages were read.
SET search_path = alip, public;

-- pass 5 of the tally: the document check
ALTER TABLE tally DROP CONSTRAINT tally_pass_no_check;
ALTER TABLE tally ADD CONSTRAINT tally_pass_no_check CHECK (pass_no BETWEEN 1 AND 5);
ALTER TABLE tally_reference DROP CONSTRAINT tally_reference_pass_no_check;
ALTER TABLE tally_reference ADD CONSTRAINT tally_reference_pass_no_check CHECK (pass_no BETWEEN 1 AND 5);

-- a job of its own, so that it runs in the worker and never inside a web request
ALTER TABLE job DROP CONSTRAINT job_kind_check;
ALTER TABLE job ADD CONSTRAINT job_kind_check CHECK (kind IN ('pipeline','retally','reindex','export','seizure_check'));

ALTER TABLE llm_call DROP CONSTRAINT llm_call_purpose_check;
ALTER TABLE llm_call ADD CONSTRAINT llm_call_purpose_check
  CHECK (purpose IN ('read_page','classify_pages','extract_parts','seizure_items','seizure_check'));

-- one run = one press of the button: the whole case, or one seizure memo
CREATE TABLE seizure_check_run (
  id          bigserial PRIMARY KEY,
  case_id     int NOT NULL REFERENCES court_case ON DELETE CASCADE,
  seizure_id  int REFERENCES seizure ON DELETE CASCADE,          -- NULL: every memo of the case
  job_id      bigint REFERENCES job ON DELETE SET NULL,
  status      text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','failed')),
  items       int NOT NULL DEFAULT 0,                             -- articles to check when the run was asked for
  model       text,
  effort      text,
  stats       jsonb NOT NULL DEFAULT '{}',
  started_by  text NOT NULL CHECK (started_by !~ '^(system|rule|ml|llm):'),
  created_at  timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz
);
CREATE INDEX ON seizure_check_run (case_id, id DESC);

-- the result for one article in one run; the latest row of an article is its position under the rules
CREATE TABLE seizure_check (
  id             bigserial PRIMARY KEY,
  run_id         bigint NOT NULL REFERENCES seizure_check_run ON DELETE CASCADE,
  seized_item_id int NOT NULL REFERENCES seized_item ON DELETE CASCADE,
  status         text NOT NULL CHECK (status IN ('FOUND','MENTION_ONLY','NOT_FOUND','NEEDS_PERSON')),
  documents      jsonb NOT NULL DEFAULT '[]',      -- every document found: book_id, page, last_page, quote, date, matched fields
  mentions       jsonb NOT NULL DEFAULT '[]',      -- where it is only named
  near_misses    jsonb NOT NULL DEFAULT '[]',      -- the closest documents that were rejected, with the reason
  matched_on     text,
  undated        boolean NOT NULL DEFAULT false,   -- found on a document that carries no date (rule R3 c)
  memo_date_not_stated boolean NOT NULL DEFAULT false,
  ocr_uncertain  boolean NOT NULL DEFAULT false,
  reason         text,
  search         jsonb NOT NULL DEFAULT '{}',      -- the search record: keys looked for, pages read, images opened
  model          text,
  created_by     text NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (run_id, seized_item_id)
);
CREATE INDEX ON seizure_check (seized_item_id, id DESC);

COMMENT ON TABLE seizure_check IS
  'The seizure item check by rules R1-R9 (D-44): FOUND / MENTION ONLY / NOT FOUND / needs a person, with proof and the search record.';
