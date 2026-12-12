-- ALIP v3: record of every call to the language model (decision of the user, 30 Nov 2026: use the Claude API,
-- as ALIP v2 does, so that the tables are filled). One row per call: what it was for, how many tokens, what
-- came back and how much of it the proof gate threw away. The text sent is NOT stored here (it is the page text
-- already in page_ocr); nothing a model returns is ever stored as confirmed.
SET search_path = alip, public;

CREATE TABLE llm_call (
  id bigserial PRIMARY KEY,
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  case_id int NOT NULL REFERENCES court_case,
  book_id int REFERENCES book,
  span_id int REFERENCES segment_span ON DELETE SET NULL,
  purpose text NOT NULL CHECK (purpose IN ('read_page','classify_pages','extract_parts','seizure_items')),
  model text NOT NULL,
  input_tokens int, output_tokens int,
  stop_reason text,
  rows_returned int NOT NULL DEFAULT 0,
  rows_kept int NOT NULL DEFAULT 0,
  rows_discarded_no_proof int NOT NULL DEFAULT 0,       -- the quote was not found on the cited page
  rows_refused_by_database int NOT NULL DEFAULT 0,
  error text
);
CREATE INDEX ON llm_call (case_id, at);
CREATE INDEX ON llm_call (book_id, purpose);
