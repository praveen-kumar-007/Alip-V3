-- ALIP v3: bundle, page, report-chain, people and review extensions (architecture chapter 14).
-- Everything here is ADDITIVE to the tested core. No core CHECK, UNIQUE or view is weakened, with ONE
-- documented exception: page_ocr.engine also accepts 'pdftext' (the text layer of a born-digital or
-- re-typed PDF, used as an independent reading). See docs/DECISIONS.md, D-03.
SET search_path = alip, public;

-- ---------- court_case ----------
ALTER TABLE court_case
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN created_by text;

-- ---------- book ----------
ALTER TABLE book
  ADD COLUMN storage_path text,                 -- path under data/originals, derived from the hash, never from the upload name
  ADD COLUMN size_bytes bigint,
  ADD COLUMN uploaded_by text,
  ADD COLUMN render_dpi int,
  ADD COLUMN state text NOT NULL DEFAULT 'uploaded'
      CHECK (state IN ('uploaded','processing','review','finished','failed')),
  ADD COLUMN finished_at timestamptz,
  ADD COLUMN finished_by text,
  ADD COLUMN notes text;

-- Evidence integrity: the identity of an uploaded file never changes after insert.
CREATE FUNCTION book_identity_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.sha256 <> OLD.sha256 OR NEW.page_count <> OLD.page_count OR NEW.case_id <> OLD.case_id
     OR NEW.kind <> OLD.kind OR NEW.file_name <> OLD.file_name
     OR NEW.storage_path IS DISTINCT FROM OLD.storage_path AND OLD.storage_path IS NOT NULL THEN
    RAISE EXCEPTION 'book %: sha256, page_count, case, kind, file name and storage path are immutable', OLD.id
      USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER book_identity_immutable_trg BEFORE UPDATE ON book FOR EACH ROW EXECUTE FUNCTION book_identity_immutable();

-- ---------- page ----------
ALTER TABLE page
  ADD COLUMN image_path text,
  ADD COLUMN width_px int, ADD COLUMN height_px int,
  ADD COLUMN printed_page_raw text,             -- the characters read, before digit normalisation
  ADD COLUMN printed_page_confidence numeric(4,3),
  ADD COLUMN printed_page_source text,          -- 'top_line' | 'bottom_line' | 'person'
  ADD COLUMN has_text_layer boolean NOT NULL DEFAULT false,
  ADD COLUMN is_blank boolean NOT NULL DEFAULT false;

-- ---------- page_ocr ----------
ALTER TABLE page_ocr DROP CONSTRAINT page_ocr_engine_check;
ALTER TABLE page_ocr ADD CONSTRAINT page_ocr_engine_check
  CHECK (engine IN ('tesseract','paddle','easyocr','claude','pdftext'));
ALTER TABLE page_ocr
  ADD COLUMN words_json jsonb NOT NULL DEFAULT '[]',   -- [{t,c,x,y,w,h,line,block}] ; x,y,w,h as fractions of the page
  ADD COLUMN engine_version text,
  ADD COLUMN lang text,
  ADD COLUMN word_count int NOT NULL DEFAULT 0,
  ADD COLUMN low_conf_words int NOT NULL DEFAULT 0,
  ADD COLUMN raw_path text,                            -- raw engine output on disk (TSV for Tesseract)
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();

-- OCR rows are evidence of what the machine read: they are replaced only by re-running the same engine,
-- never edited in place by a person. A person's reading is stored on ocr_disagreement.chosen_reading.
CREATE FUNCTION page_ocr_text_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.text <> OLD.text OR NEW.engine <> OLD.engine OR NEW.page_id <> OLD.page_id THEN
    RAISE EXCEPTION 'page_ocr %: an OCR reading is never overwritten', OLD.id USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER page_ocr_text_immutable_trg BEFORE UPDATE ON page_ocr FOR EACH ROW EXECUTE FUNCTION page_ocr_text_immutable();

-- ---------- issue ----------
ALTER TABLE issue
  ADD COLUMN case_id int REFERENCES court_case,
  ADD COLUMN book_id int REFERENCES book,
  ADD COLUMN charge_sheet_id int REFERENCES charge_sheet,
  ADD COLUMN details jsonb NOT NULL DEFAULT '{}',
  ADD COLUMN dedupe_key text UNIQUE,            -- makes every stage idempotent: the same finding is raised once
  ADD COLUMN created_by text NOT NULL DEFAULT 'system',
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN resolved_by text,
  ADD COLUMN resolved_at timestamptz,
  ADD COLUMN resolution_note text,
  ADD CONSTRAINT issue_resolution_attributed CHECK (status = 'open' OR resolved_by IS NOT NULL);
CREATE INDEX ON issue (case_id, status);
CREATE INDEX ON issue (book_id, status);

-- ---------- ocr_disagreement ----------
ALTER TABLE ocr_disagreement
  ADD COLUMN engine_1 text, ADD COLUMN engine_2 text,
  ADD COLUMN chosen_reading text,               -- what a person decided; reading_1/reading_2 are never changed
  ADD COLUMN resolved_by text, ADD COLUMN resolved_at timestamptz,
  ADD CONSTRAINT ocr_disagreement_choice_attributed CHECK (chosen_reading IS NULL OR resolved_by IS NOT NULL);
CREATE INDEX ON ocr_disagreement (page_id);

-- ---------- review: a person's decision (chapter 14.6) ----------
CREATE TABLE review (
  id serial PRIMARY KEY,
  issue_id int REFERENCES issue,
  span_id int REFERENCES segment_span,
  entity text, entity_id text,                  -- for decisions on other rows (boundary, tally, fact ...)
  reviewer text NOT NULL,
  decision text NOT NULL CHECK (decision IN ('confirmed','corrected','rejected')),
  note text,
  decided_at timestamptz NOT NULL DEFAULT now(),
  CHECK (issue_id IS NOT NULL OR span_id IS NOT NULL OR (entity IS NOT NULL AND entity_id IS NOT NULL))
);

-- ---------- charge_sheet: header, signature and receipt fields (parts 3, 4, 23) ----------
ALTER TABLE charge_sheet
  ADD COLUMN report_no_norm text,
  ADD COLUMN ps_name text, ADD COLUMN district text, ADD COLUMN court text,
  ADD COLUMN io_name text, ADD COLUMN io_rank text,
  ADD COLUMN submitted_at text,                 -- as written, e.g. '11/12/2002, 14:00 to 17:00'
  ADD COLUMN signed_on date,
  ADD COLUMN forwarded_by text, ADD COLUMN forwarded_on date,
  ADD COLUMN received_by_court_on date,
  ADD COLUMN suggested_by text,
  ADD COLUMN confirmed_by text, ADD COLUMN confirmed_at timestamptz,
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();

-- Where a report sits: one report can spread over many books and one book can hold many reports (10.2).
-- A boundary is a suggestion, with its evidence, until a person confirms it. Code never confirms.
CREATE TABLE charge_sheet_extent (
  id serial PRIMARY KEY,
  charge_sheet_id int NOT NULL REFERENCES charge_sheet,
  book_id int NOT NULL REFERENCES book,
  start_page int NOT NULL CHECK (start_page >= 1),
  end_page int NOT NULL,
  start_signal text, start_evidence_page int, start_evidence_text text,
  end_signal text, end_evidence_page int, end_evidence_text text,
  score numeric(4,3),
  suggested_by text NOT NULL,
  confirmed_by text, confirmed_at timestamptz,
  CHECK (end_page >= start_page),
  CHECK (confirmed_by IS NULL OR confirmed_by NOT LIKE 'system:%' AND confirmed_by NOT LIKE 'rule:%')
);
CREATE INDEX ON charge_sheet_extent (book_id, start_page);

ALTER TABLE charge_sheet_number_variant
  ADD COLUMN kind text NOT NULL DEFAULT 'number' CHECK (kind IN ('number','date')),
  ADD COLUMN normalised text,
  ADD COLUMN book_id int REFERENCES book,
  ADD COLUMN file_page int,
  ADD COLUMN evidence_text text;
ALTER TABLE charge_sheet_number_variant ADD FOREIGN KEY (page_id) REFERENCES page;
-- At most one accepted form per report and kind.
CREATE UNIQUE INDEX one_accepted_variant ON charge_sheet_number_variant (charge_sheet_id, kind) WHERE accepted;

CREATE TABLE charge_sheet_change (
  id serial PRIMARY KEY,
  charge_sheet_id int NOT NULL REFERENCES charge_sheet,
  change_kind text NOT NULL CHECK (change_kind IN
    ('adds_accused','drops_accused','adds_section','drops_section','adds_evidence','page_differs','other')),
  detail text NOT NULL,
  person_id int REFERENCES person,
  section text,
  book_id int REFERENCES book, page_ref int,
  suggested_by text, confirmed_by text, confirmed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE VIEW v_charge_sheet_chain AS
WITH RECURSIVE chain AS (
  SELECT cs.id, cs.fir_id, cs.label, cs.report_type, cs.report_date, cs.supplements_id, cs.id AS root_id, 1 AS depth
  FROM charge_sheet cs WHERE cs.supplements_id IS NULL
  UNION ALL
  SELECT cs.id, cs.fir_id, cs.label, cs.report_type, cs.report_date, cs.supplements_id, c.root_id, c.depth + 1
  FROM charge_sheet cs JOIN chain c ON cs.supplements_id = c.id WHERE c.depth < 100
)
SELECT f.case_id, c.root_id, c.depth, c.id AS charge_sheet_id, c.label, c.report_type, c.report_date, c.supplements_id
FROM chain c JOIN fir f ON f.id = c.fir_id;

-- ---------- page duplicates ----------
ALTER TABLE page_duplicate
  ADD COLUMN text_engine text,
  ADD COLUMN method text,                       -- 'image_hash' | 'text_hash' | 'text_similarity'
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();
CREATE UNIQUE INDEX one_duplicate_link ON page_duplicate (page_id, original_page_id);

-- ---------- bundle index ----------
ALTER TABLE document_index_item
  ADD COLUMN charge_sheet_id int REFERENCES charge_sheet,
  ADD COLUMN index_file_page int,               -- the page of the index the row was read from
  ADD COLUMN row_text text,                     -- the row exactly as read
  ADD COLUMN printed_page_raw text,
  ADD COLUMN resolved_by text,                  -- 'offset' | 'heading_match' | a person
  ADD COLUMN suggested_by text, ADD COLUMN confirmed_by text, ADD COLUMN confirmed_at timestamptz;

-- ---------- segmentation ----------
ALTER TABLE segment_span
  ADD COLUMN rule_name text,
  ADD COLUMN evidence_page int,
  ADD COLUMN evidence_text text,
  ADD COLUMN score numeric(4,3),
  ADD COLUMN note text,
  ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
  ADD CONSTRAINT span_confirmed_by_a_person
    CHECK (confirmed_by IS NULL OR (confirmed_at IS NOT NULL AND confirmed_by NOT LIKE 'system:%'
           AND confirmed_by NOT LIKE 'rule:%' AND confirmed_by NOT LIKE 'ml:%' AND confirmed_by NOT LIKE 'llm:%'));
CREATE INDEX ON segment_span (charge_sheet_id, code);

ALTER TABLE segment_status
  ADD COLUMN suggested_by text,
  ADD COLUMN confirmed_by text, ADD COLUMN confirmed_at timestamptz,
  ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now();

-- Coverage counted on CONFIRMED spans only (section 15.1: "a page counts as covered only when a person
-- has confirmed its span"). The core view v_coverage_reconciliation counts every span and is kept as is.
CREATE VIEW v_coverage_confirmed AS
SELECT b.id AS book_id, b.case_id, b.file_name, b.page_count AS pages_in_book,
  (SELECT count(*) FROM page p WHERE p.book_id = b.id) AS page_rows,
  (SELECT count(*) FROM page p WHERE p.book_id = b.id AND EXISTS
     (SELECT 1 FROM segment_span s WHERE s.book_id = b.id AND s.confirmed_by IS NOT NULL AND s.code <> 'X99'
        AND p.file_page BETWEEN s.start_page AND s.end_page)) AS pages_confirmed,
  (SELECT count(*) FROM page p WHERE p.book_id = b.id AND EXISTS
     (SELECT 1 FROM segment_span s WHERE s.book_id = b.id AND p.file_page BETWEEN s.start_page AND s.end_page)) AS pages_covered,
  (SELECT count(*) FROM check_x99_not_empty x WHERE x.book_id = b.id) AS pages_in_x99,
  (SELECT count(*) FROM segment_span s WHERE s.book_id = b.id AND s.confirmed_by IS NULL) AS spans_unconfirmed
FROM book b;

CREATE VIEW check_pages_not_confirmed AS
SELECT p.book_id, p.file_page FROM page p
WHERE NOT EXISTS (SELECT 1 FROM segment_span s WHERE s.book_id = p.book_id AND s.confirmed_by IS NOT NULL
                    AND s.code <> 'X99' AND p.file_page BETWEEN s.start_page AND s.end_page);

-- The gate, in the database: a book cannot be marked finished while its coverage checks show rows.
CREATE FUNCTION book_finish_gate() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE n_gap int; n_x99 int; n_unconf int; n_rows int; n_status int;
BEGIN
  IF NEW.state = 'finished' AND OLD.state IS DISTINCT FROM 'finished' THEN
    SELECT count(*) INTO n_rows FROM alip.page WHERE book_id = NEW.id;
    SELECT count(*) INTO n_gap FROM alip.check_pages_without_span WHERE book_id = NEW.id;
    SELECT count(*) INTO n_x99 FROM alip.check_x99_not_empty WHERE book_id = NEW.id;
    SELECT count(*) INTO n_unconf FROM alip.check_pages_not_confirmed WHERE book_id = NEW.id;
    SELECT count(*) INTO n_status FROM alip.check_missing_segment_status m
      WHERE m.charge_sheet_id IN (SELECT charge_sheet_id FROM alip.charge_sheet_extent WHERE book_id = NEW.id);
    IF n_rows <> NEW.page_count OR n_gap > 0 OR n_x99 > 0 OR n_unconf > 0 OR n_status > 0 THEN
      RAISE EXCEPTION 'book % cannot be finished: page rows %/%, pages without a span %, pages only in X99 %, pages without a confirmed span %, missing status rows %',
        NEW.id, n_rows, NEW.page_count, n_gap, n_x99, n_unconf, n_status USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.finished_by IS NULL THEN
      RAISE EXCEPTION 'book % cannot be finished without finished_by', NEW.id USING ERRCODE = 'check_violation';
    END IF;
    NEW.finished_at := now();
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER book_finish_gate_trg BEFORE UPDATE ON book FOR EACH ROW EXECUTE FUNCTION book_finish_gate();

-- Offset runs inside one book (chapter 4): consecutive numbered pages that share one offset.
CREATE VIEW v_page_offset_runs AS
SELECT book_id, page_offset, min(file_page) AS from_file_page, max(file_page) AS to_file_page,
       min(printed_page) AS from_printed, max(printed_page) AS to_printed, count(*) AS pages
FROM (SELECT p.*, file_page - row_number() OVER (PARTITION BY book_id, page_offset ORDER BY file_page) AS grp
      FROM page p WHERE printed_page IS NOT NULL) x
GROUP BY book_id, page_offset, grp;

-- ---------- people ----------
ALTER TABLE person
  ADD COLUMN created_by text, ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN notes text;
CREATE TABLE person_name_variant (
  id serial PRIMARY KEY,
  person_id int NOT NULL REFERENCES person,
  written_name text NOT NULL,
  book_id int NOT NULL REFERENCES book,
  page_ref int NOT NULL CHECK (page_ref >= 1),   -- every spelling keeps its page
  role_hint text,
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (person_id, written_name, book_id, page_ref)
);
-- Two similar names are never merged by the machine: it may only propose, a person decides.
CREATE TABLE person_merge_suggestion (
  id serial PRIMARY KEY,
  person_a int NOT NULL REFERENCES person,
  person_b int NOT NULL REFERENCES person,
  score numeric(4,3) NOT NULL,
  reason text NOT NULL,
  decision text CHECK (decision IN ('same_person','different_people')),
  decided_by text, decided_at timestamptz,
  CHECK (person_a < person_b),
  CHECK (decision IS NULL OR decided_by IS NOT NULL),
  UNIQUE (person_a, person_b)
);
