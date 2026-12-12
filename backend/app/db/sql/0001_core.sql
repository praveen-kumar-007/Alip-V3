-- ALIP v3 core schema: segmentation, evidence, handover, tally.
-- SOURCE: docs/spec/ALIP_v3_Architecture.pdf, Appendix C (pages 59-61), revision 2 of 30 Nov 2026.
-- Reproduced WITHOUT changing a rule. The only edits against the appendix are:
--   1. "DROP SCHEMA IF EXISTS alip CASCADE" is removed (a migration must never destroy data).
--   2. One line of v_identifier_conflict that the PDF text layer broke across two lines is rejoined
--      ('LOW (original + xerox)'); the value is confirmed by the T7 log in Appendix D.
-- 25 tables, 17 views. Constraint names are left to PostgreSQL so that they equal the names in the
-- Appendix D log (segment_status_check, charge_sheet_check1, tally_check3 ...). Do not name them.
-- Facts carry proof: span_id + page. Nothing is overwritten. Completeness is a set of zero-row views.
CREATE SCHEMA alip;
SET search_path = alip;

-- ---------- 0. Reference ----------
CREATE TABLE segment_code (
  code            text PRIMARY KEY,
  family          text NOT NULL CHECK (family IN ('M','X')),   -- M33A-M33M are family M (decision of 30 Nov 2026)
  side            text NOT NULL DEFAULT 'report' CHECK (side IN ('report','supplied')), -- 'supplied' = M33A-M33M (what the police handed over)
  name            text NOT NULL,
  part_nos        int[] NOT NULL DEFAULT '{}',   -- which of the 23 parts it feeds
  is_required     boolean NOT NULL DEFAULT true,
  in_form_column  boolean NOT NULL DEFAULT false -- true for M04-M08, M10 (columns inside M02)
);
CREATE TABLE status_value (status text PRIMARY KEY, needs_span text NOT NULL, needs_other_cs boolean NOT NULL);
INSERT INTO status_value VALUES
 ('PRESENT','yes',false),('PARTIAL','yes',false),('ERROR','yes',false),('LATE','yes',false),
 ('MISSING','no',false),('NA','no',false),
 ('MISFILED','any',true),('NOT_REPEATED','any',true),('COPY_ONLY','any',true);

-- ---------- 1. Case and report chain ----------
CREATE TABLE court_case (id serial PRIMARY KEY, label text UNIQUE NOT NULL, court text, notes text);
CREATE TABLE fir (
  id serial PRIMARY KEY, case_id int NOT NULL REFERENCES court_case,
  fir_no text NOT NULL, fir_date_time timestamptz, police_station text,
  is_this_case boolean NOT NULL DEFAULT true,
  UNIQUE (case_id, fir_no)
);
CREATE TABLE charge_sheet (
  id serial PRIMARY KEY, fir_id int NOT NULL REFERENCES fir,
  label text NOT NULL,                       -- e.g. 'CS 146/02'
  report_no text, report_date date,
  report_type text NOT NULL CHECK (report_type IN
    ('original','supplementary','further','closure_A','closure_B','closure_C','other')),
  supplements_id int REFERENCES charge_sheet,
  chain_seq int NOT NULL DEFAULT 1,
  known_from_summary_only boolean NOT NULL DEFAULT false,
  is_framing_report boolean NOT NULL DEFAULT false,
  filed_on date,
  UNIQUE (fir_id, label),
  CHECK (report_type NOT IN ('supplementary','further') OR supplements_id IS NOT NULL),
  CHECK (supplements_id IS NULL OR supplements_id <> id)
);
CREATE TABLE charge_sheet_number_variant (
  id serial PRIMARY KEY, charge_sheet_id int NOT NULL REFERENCES charge_sheet,
  written_form text NOT NULL, page_id int, accepted boolean NOT NULL DEFAULT false
);

-- ---------- 2. Bundle and pages ----------
CREATE TABLE book (
  id serial PRIMARY KEY, case_id int NOT NULL REFERENCES court_case,
  kind text NOT NULL CHECK (kind IN ('chargesheet','supplementary')),
  file_name text NOT NULL, sha256 text NOT NULL, page_count int NOT NULL CHECK (page_count > 0),
  uploaded_at timestamptz NOT NULL DEFAULT now(), UNIQUE (case_id, sha256),
  -- a supplementary book is a NEW book: it carries the date it was received and the report it is for
  received_on date, for_charge_sheet_id int,
  CHECK (kind <> 'supplementary' OR (received_on IS NOT NULL AND for_charge_sheet_id IS NOT NULL))
);
ALTER TABLE book ADD FOREIGN KEY (for_charge_sheet_id) REFERENCES charge_sheet;
CREATE TABLE page (
  id serial PRIMARY KEY, book_id int NOT NULL REFERENCES book,
  file_page int NOT NULL CHECK (file_page >= 1),
  printed_page int, page_offset int GENERATED ALWAYS AS (file_page - printed_page) STORED,
  typed_part_no int, part_page int, text_hash text, image_hash text,
  UNIQUE (book_id, file_page)
);
CREATE TABLE page_ocr (
  id serial PRIMARY KEY, page_id int NOT NULL REFERENCES page,
  engine text NOT NULL CHECK (engine IN ('tesseract','paddle','easyocr','claude')),
  text text NOT NULL, avg_confidence numeric(5,2), UNIQUE (page_id, engine)
);
CREATE TABLE page_duplicate (
  id serial PRIMARY KEY, page_id int NOT NULL REFERENCES page, original_page_id int NOT NULL REFERENCES page,
  kind text NOT NULL CHECK (kind IN ('exact','near')), similarity numeric(5,2),
  CHECK (page_id <> original_page_id)
);
CREATE TABLE document_index_item (
  id serial PRIMARY KEY, book_id int NOT NULL REFERENCES book, serial_no text NOT NULL,
  particulars text NOT NULL, printed_page int, file_page int, anomaly text
);

-- ---------- 3. Segmentation ----------
CREATE TABLE segment_span (
  id serial PRIMARY KEY,
  charge_sheet_id int REFERENCES charge_sheet,           -- NULL only for X codes outside any report
  book_id int NOT NULL REFERENCES book,
  code text NOT NULL REFERENCES segment_code,
  start_page int NOT NULL, end_page int NOT NULL,
  region text NOT NULL DEFAULT 'full' CHECK (region IN ('full','top','bottom')),
  parent_span_id int REFERENCES segment_span,
  suggested_by text, confirmed_by text, confirmed_at timestamptz,
  CHECK (end_page >= start_page),
  CHECK (parent_span_id IS NULL OR parent_span_id <> id)
);
CREATE INDEX ON segment_span (book_id, start_page, end_page);
CREATE TABLE segment_status (
  id serial PRIMARY KEY,
  charge_sheet_id int NOT NULL REFERENCES charge_sheet,
  code text NOT NULL REFERENCES segment_code,
  status text NOT NULL REFERENCES status_value,
  other_charge_sheet_id int REFERENCES charge_sheet,
  note text,
  UNIQUE (charge_sheet_id, code),
  CHECK (status NOT IN ('MISFILED','NOT_REPEATED','COPY_ONLY') OR other_charge_sheet_id IS NOT NULL),
  CHECK (other_charge_sheet_id IS NULL OR other_charge_sheet_id <> charge_sheet_id)
);
-- M-code spans must belong to a report
ALTER TABLE segment_span ADD CONSTRAINT m_needs_report
  CHECK (charge_sheet_id IS NOT NULL OR code LIKE 'X%' OR code LIKE 'M33%');

-- ---------- 4. People, issues, review ----------
CREATE TABLE person (id serial PRIMARY KEY, case_id int NOT NULL REFERENCES court_case,
  canonical_name text NOT NULL, kind text NOT NULL DEFAULT 'person' CHECK (kind IN ('person','organisation')));
CREATE TABLE issue (id serial PRIMARY KEY, kind text NOT NULL, severity text NOT NULL DEFAULT 'normal',
  page_id int REFERENCES page, span_id int REFERENCES segment_span, description text NOT NULL,
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved','rejected')));
CREATE TABLE ocr_disagreement (id serial PRIMARY KEY, page_id int NOT NULL REFERENCES page,
  word_box text, reading_1 text NOT NULL, reading_2 text NOT NULL, is_digit boolean NOT NULL,
  issue_id int REFERENCES issue,
  CHECK (NOT is_digit OR issue_id IS NOT NULL));      -- a digit disagreement always has an issue

-- ---------- 5. Seizure list (charge sheet side) ----------
CREATE TABLE seizure (id serial PRIMARY KEY, case_id int NOT NULL REFERENCES court_case,
  memo_no text NOT NULL, memo_date date, place text, by_other_agency text, span_id int REFERENCES segment_span,
  UNIQUE (case_id, memo_no, memo_date));
CREATE TABLE charge_sheet_seizure (charge_sheet_id int REFERENCES charge_sheet, seizure_id int REFERENCES seizure,
  relation text NOT NULL CHECK (relation IN ('FILED_HERE','RELIED_NOT_REPEATED','COPY_ONLY','MENTIONED_ONLY')),
  PRIMARY KEY (charge_sheet_id, seizure_id));
CREATE TABLE seized_item (id serial PRIMARY KEY, seizure_id int NOT NULL REFERENCES seizure,
  item_no_as_written text NOT NULL, description text NOT NULL,
  item_kind text NOT NULL REFERENCES segment_code CHECK (item_kind LIKE 'M33%'),
  copy_kind text NOT NULL DEFAULT 'unknown' CHECK (copy_kind IN ('original','xerox','unknown')),
  quantity text, item_date date, amount numeric(18,2), pages_stated text, span_id int REFERENCES segment_span);

-- ---------- 6. Handover side ----------
CREATE TABLE handover_event (id serial PRIMARY KEY, case_id int NOT NULL REFERENCES court_case,
  handed_on date, handed_by text, to_accused_id int REFERENCES person,
  mode text NOT NULL CHECK (mode IN ('in_chargesheet_bundle','paper','cd','pen_drive','email','inspection_only','not_supplied')),
  book_id int REFERENCES book,                 -- the supplementary book (or the charge sheet book for in_chargesheet_bundle)
  covering_letter text, receipt text, court_order text);
CREATE TABLE handover_item (id serial PRIMARY KEY, event_id int NOT NULL REFERENCES handover_event,
  item_kind text NOT NULL REFERENCES segment_code CHECK (item_kind LIKE 'M33%'),
  copy_kind text NOT NULL DEFAULT 'unknown' CHECK (copy_kind IN ('original','xerox','unknown')),
  description text NOT NULL, span_id int REFERENCES segment_span, pages text,
  extra_fields jsonb NOT NULL DEFAULT '{}');
CREATE TABLE doc_identifier (id serial PRIMARY KEY,
  seized_item_id int REFERENCES seized_item, handover_item_id int REFERENCES handover_item,
  id_kind text NOT NULL CHECK (id_kind IN ('cheque','contract_note','account','serial','resolution','other')),
  value_as_written text NOT NULL, value_norm text NOT NULL,
  CHECK ((seized_item_id IS NULL) <> (handover_item_id IS NULL)));  -- tagged to exactly one side
CREATE INDEX ON doc_identifier (id_kind, value_norm);

-- ---------- 7. Tally ----------
CREATE TABLE tally (id serial PRIMARY KEY,
  seized_item_id int REFERENCES seized_item, handover_item_id int REFERENCES handover_item,
  status text NOT NULL CHECK (status IN ('MATCHED','PARTIAL','PROBABLE','NOT_SUPPLIED','UNLISTED','REJECTED')),
  pass_no int CHECK (pass_no BETWEEN 1 AND 4), similarity numeric(5,2), missing_pages text,
  confirmed_by text,
  CHECK (status <> 'NOT_SUPPLIED' OR (handover_item_id IS NULL AND seized_item_id IS NOT NULL)),
  CHECK (status <> 'UNLISTED'     OR (seized_item_id IS NULL AND handover_item_id IS NOT NULL)),
  CHECK (status NOT IN ('MATCHED','PARTIAL','PROBABLE','REJECTED')
         OR (seized_item_id IS NOT NULL AND handover_item_id IS NOT NULL)),
  CHECK (status <> 'MATCHED' OR pass_no <> 4 OR confirmed_by IS NOT NULL),   -- semantic match needs a person
  CHECK (status <> 'PARTIAL' OR missing_pages IS NOT NULL)
);
-- One tally line per seized item. Where the item was found is kept in tally_reference (can be two places).
CREATE UNIQUE INDEX one_tally_per_seized_item ON tally (seized_item_id) WHERE seized_item_id IS NOT NULL;
CREATE TABLE tally_reference (id serial PRIMARY KEY,
  tally_id int NOT NULL REFERENCES tally, handover_item_id int NOT NULL REFERENCES handover_item,
  UNIQUE (tally_id, handover_item_id));
-- Same identifier on two or more seized articles: shown, never merged. A person decides.
CREATE TABLE conflict_decision (id serial PRIMARY KEY,
  id_kind text NOT NULL, value_norm text NOT NULL,
  decision text NOT NULL CHECK (decision IN ('same_item','two_items','ocr_error','genuine_irregularity')),
  decided_by text NOT NULL, decided_at timestamptz NOT NULL DEFAULT now(), note text,
  UNIQUE (id_kind, value_norm));

-- ================= CHECK VIEWS (each must return zero rows) =================
CREATE VIEW check_pages_without_span AS
SELECT p.book_id, p.file_page FROM page p
WHERE NOT EXISTS (SELECT 1 FROM segment_span s
  WHERE s.book_id = p.book_id AND p.file_page BETWEEN s.start_page AND s.end_page);

CREATE VIEW check_missing_segment_status AS
SELECT cs.id AS charge_sheet_id, cs.label, c.code
FROM charge_sheet cs CROSS JOIN segment_code c
WHERE c.family = 'M' AND c.is_required
  AND NOT EXISTS (SELECT 1 FROM segment_status st WHERE st.charge_sheet_id = cs.id AND st.code = c.code)
  AND NOT cs.known_from_summary_only;

CREATE VIEW check_status_without_span AS          -- PRESENT/PARTIAL/ERROR/LATE need a span (form columns excepted)
SELECT st.charge_sheet_id, st.code, st.status FROM segment_status st
JOIN status_value v USING (status) JOIN segment_code c ON c.code = st.code
WHERE v.needs_span = 'yes' AND NOT c.in_form_column
  AND NOT EXISTS (SELECT 1 FROM segment_span s WHERE s.charge_sheet_id = st.charge_sheet_id AND s.code = st.code);

CREATE VIEW check_span_contradicts_status AS     -- MISSING / NA but a span exists
SELECT st.charge_sheet_id, st.code, st.status FROM segment_status st
JOIN status_value v USING (status)
WHERE v.needs_span = 'no'
  AND EXISTS (SELECT 1 FROM segment_span s WHERE s.charge_sheet_id = st.charge_sheet_id AND s.code = st.code);

CREATE VIEW check_span_outside_book AS
SELECT s.id, s.book_id, s.start_page, s.end_page, b.page_count FROM segment_span s
JOIN book b ON b.id = s.book_id WHERE s.end_page > b.page_count;

CREATE VIEW check_broken_chain AS
SELECT cs.id, cs.label FROM charge_sheet cs LEFT JOIN charge_sheet prev ON prev.id = cs.supplements_id
WHERE cs.report_type IN ('supplementary','further')
  AND (prev.id IS NULL OR cs.report_date < prev.report_date);

CREATE VIEW check_x99_not_empty AS
SELECT p.book_id, p.file_page FROM page p
WHERE EXISTS (SELECT 1 FROM segment_span s WHERE s.book_id=p.book_id AND s.code='X99'
              AND p.file_page BETWEEN s.start_page AND s.end_page)
  AND NOT EXISTS (SELECT 1 FROM segment_span s WHERE s.book_id=p.book_id AND s.code<>'X99'
              AND p.file_page BETWEEN s.start_page AND s.end_page);

CREATE VIEW check_seized_items_untallied AS
SELECT si.id, si.item_no_as_written FROM seized_item si
WHERE NOT EXISTS (SELECT 1 FROM tally t WHERE t.seized_item_id = si.id);

CREATE VIEW v_coverage_reconciliation AS
SELECT b.id AS book_id, b.file_name, b.page_count AS pages_in_book,
  (SELECT count(*) FROM page p WHERE p.book_id=b.id) AS page_rows,
  (SELECT count(*) FROM page p WHERE p.book_id=b.id AND EXISTS
     (SELECT 1 FROM segment_span s WHERE s.book_id=b.id AND p.file_page BETWEEN s.start_page AND s.end_page)) AS pages_covered,
  (SELECT count(*) FROM page p WHERE p.book_id=b.id AND EXISTS
     (SELECT 1 FROM segment_span s WHERE s.book_id=b.id AND s.code='X99' AND p.file_page BETWEEN s.start_page AND s.end_page)
     AND NOT EXISTS (SELECT 1 FROM segment_span s WHERE s.book_id=b.id AND s.code<>'X99' AND p.file_page BETWEEN s.start_page AND s.end_page)) AS pages_in_x99,
  (SELECT count(*) FROM page p WHERE p.book_id=b.id AND
     (SELECT count(*) FROM segment_span s WHERE s.book_id=b.id AND p.file_page BETWEEN s.start_page AND s.end_page) > 1) AS pages_in_two_spans,
  (SELECT count(*) FROM segment_span s WHERE s.book_id=b.id) AS span_count
FROM book b;

CREATE VIEW check_counts_reconcile AS
SELECT book_id, file_name, pages_in_book, page_rows, pages_covered, pages_in_x99
FROM v_coverage_reconciliation
WHERE pages_in_book <> page_rows OR pages_in_book <> pages_covered OR pages_in_x99 <> 0;

-- Register: what the seizure list says, what was supplied, where it was found, what is missing.
-- One row per seized item. Where it was found is derived from tally_reference (never double counted).
CREATE VIEW v_seizure_supply_register AS
SELECT sz.memo_no, si.item_no_as_written AS item_no, si.item_kind, si.copy_kind AS listed_copy_kind,
  si.description AS written_in_list,
  COALESCE(CASE t.status
     WHEN 'MATCHED' THEN 'SUPPLIED' WHEN 'PARTIAL' THEN 'PARTLY SUPPLIED'
     WHEN 'PROBABLE' THEN 'PROBABLE' WHEN 'NOT_SUPPLIED' THEN 'NOT SUPPLIED'
     WHEN 'REJECTED' THEN 'NOT SUPPLIED' END, 'NOT YET TALLIED') AS supply_position,
  CASE
    WHEN t.id IS NULL THEN 'NOT YET TALLIED'
    WHEN bool_or(e.mode = 'in_chargesheet_bundle') AND bool_or(e.mode <> 'in_chargesheet_bundle') THEN 'IN BOTH PLACES'
    WHEN bool_or(e.mode = 'in_chargesheet_bundle') THEN 'IN CHARGE SHEET BUNDLE'
    WHEN bool_or(e.mode <> 'in_chargesheet_bundle') THEN 'IN SUPPLEMENTARY'
    ELSE 'NOT FOUND YET' END AS where_found,
  string_agg(CASE WHEN e.mode='in_chargesheet_bundle' THEN 'Charge sheet bundle, ' ELSE 'Supplementary (received '||COALESCE(b.received_on::text,'?')||'), ' END
             || hi.pages || ' [' || hi.copy_kind || ']', '; ' ORDER BY e.mode <> 'in_chargesheet_bundle') AS references_shown,
  t.missing_pages, t.pass_no, t.similarity
FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id
LEFT JOIN tally t ON t.seized_item_id = si.id
LEFT JOIN tally_reference tr ON tr.tally_id = t.id
LEFT JOIN handover_item hi ON hi.id = tr.handover_item_id
LEFT JOIN handover_event e ON e.id = hi.event_id
LEFT JOIN book b ON b.id = e.book_id
GROUP BY sz.memo_no, si.id, si.item_no_as_written, si.item_kind, si.copy_kind, si.description,
         t.id, t.status, t.missing_pages, t.pass_no, t.similarity;

CREATE VIEW v_not_supplied AS
SELECT * FROM v_seizure_supply_register WHERE supply_position IN ('NOT SUPPLIED','PARTLY SUPPLIED','NOT YET TALLIED');

CREATE VIEW v_supplied_not_listed AS
SELECT hi.id, hi.item_kind, hi.description, hi.pages FROM handover_item hi
JOIN tally t ON t.handover_item_id = hi.id WHERE t.status = 'UNLISTED';

-- After every supplementary upload the tally runs again for these items only.
CREATE VIEW v_retally_queue AS
SELECT si.id AS seized_item_id, sz.memo_no, si.item_no_as_written, t.status
FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id
LEFT JOIN tally t ON t.seized_item_id = si.id
WHERE t.id IS NULL OR t.status IN ('NOT_SUPPLIED','PARTIAL','PROBABLE','REJECTED');

-- Identifier conflicts: same cheque / contract note / account number on two or more seized articles,
-- in one memo or in different memos. Original + xerox is the milder case.
CREATE VIEW v_identifier_conflict AS
SELECT d.id_kind, d.value_norm,
  count(DISTINCT si.id) AS articles,
  CASE WHEN count(DISTINCT si.id) FILTER (WHERE si.copy_kind='original')=1 AND count(DISTINCT si.id) FILTER (WHERE si.copy_kind='xerox')=count(DISTINCT si.id)-1 THEN 'LOW (original + xerox)'
       WHEN count(DISTINCT si.id) FILTER (WHERE si.copy_kind='unknown')>0 THEN 'REVIEW (copy kind not known)'
       ELSE 'HIGH (two originals or two xerox)' END AS severity,
  string_agg('Memo '||sz.memo_no||' item '||si.item_no_as_written||' ['||si.copy_kind||'] '
             ||COALESCE('file p. '||sp.start_page,'page not recorded'), '; ' ORDER BY sz.memo_no) AS where_it_appears,
  max(cd.decision) AS decision_recorded
FROM doc_identifier d
JOIN seized_item si ON si.id = d.seized_item_id
JOIN seizure sz ON sz.id = si.seizure_id
LEFT JOIN segment_span sp ON sp.id = si.span_id
LEFT JOIN conflict_decision cd ON cd.id_kind = d.id_kind AND cd.value_norm = d.value_norm
GROUP BY d.id_kind, d.value_norm
HAVING count(DISTINCT si.id) > 1;

CREATE VIEW check_identifier_conflicts_open AS
SELECT id_kind, value_norm, severity, where_it_appears FROM v_identifier_conflict WHERE decision_recorded IS NULL;

CREATE VIEW check_summary AS
SELECT 'pages_without_span' AS chk, count(*) AS rows_found FROM check_pages_without_span UNION ALL
SELECT 'missing_segment_status', count(*) FROM check_missing_segment_status UNION ALL
SELECT 'status_without_span', count(*) FROM check_status_without_span UNION ALL
SELECT 'span_contradicts_status', count(*) FROM check_span_contradicts_status UNION ALL
SELECT 'span_outside_book', count(*) FROM check_span_outside_book UNION ALL
SELECT 'broken_chain', count(*) FROM check_broken_chain UNION ALL
SELECT 'x99_not_empty', count(*) FROM check_x99_not_empty UNION ALL
SELECT 'counts_reconcile', count(*) FROM check_counts_reconcile UNION ALL
SELECT 'seized_items_untallied', count(*) FROM check_seized_items_untallied UNION ALL
SELECT 'identifier_conflicts_open', count(*) FROM check_identifier_conflicts_open;
