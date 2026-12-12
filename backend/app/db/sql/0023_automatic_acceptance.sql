-- ALIP v3: automatic acceptance (decision D-31, the user's instruction of 2 December 2026).
--
-- "No need to confirm everything by a person. Only conflicts and mismatches should be confirmed. It should be assumed
--  that the machine has reviewed, and only a mismatch or a conflict, where there is no surety, goes to a human."
--
-- Until now a page counted only when a PERSON had confirmed its label, and a file could not be finished otherwise.
-- From here on:
--   * a label nothing speaks against is ACCEPTED AUTOMATICALLY;
--   * a label that a check found something against NEEDS A PERSON, and says why (the issue attached to it);
--   * a label a person confirmed or corrected is CONFIRMED, as before. `confirmed_by` still means a person and nothing
--     else: the machine never writes its own name there, so the record of who checked what stays true.
-- Nothing stored is changed by this file. The three states are worked out by views from what is already there.
SET search_path = alip, public;

-- Which kinds of issue wait for a person. The rule: a person is needed where the MACHINE may be wrong (two readings
-- conflict, a value it needs was not read, a step failed). A thing the PAPERS themselves show (a statement dated after
-- the report, a page that repeats another, a section written "120") is a finding for the lawyer and blocks nothing.
-- A kind not listed here waits for a person only when its severity is 'high'. A lawyer may change a row.
CREATE TABLE issue_kind_policy (
  kind text PRIMARY KEY,
  needs_person boolean NOT NULL,
  why text NOT NULL
);
INSERT INTO issue_kind_policy (kind, needs_person, why) VALUES
  -- doubts about a label (stage 12b)
  ('label_disagreement',          true,  'two readings of the page name different parts'),
  ('label_other_paper',           true,  'a second paper may begin inside the span'),
  ('label_without_proof',         true,  'the words the label rests on are not on the page'),
  ('labels_overlap',              true,  'two labels of different parts on one page'),
  ('index_label_mismatch',        true,  'the police index and the label disagree'),
  ('label_words_missing',         true,  'the text holds none of the words a paper of that part carries'),
  -- two readings of a value conflict
  ('header_field_conflict',       true,  'the same field is read differently in two places'),
  ('ocr_digit_disagreement',      true,  'the two readers disagree about a figure'),
  ('seizure_item_number_repeated', true, 'one article number is written twice in a list'),
  ('status_error',                true,  'a person marked a part as an error'),
  -- something the machine needed was not read, or a step failed
  ('fir_number_not_read',         true,  'the FIR number was not read'),
  ('memo_number_not_read',        true,  'articles stand under no memo number'),
  ('seizure_memo_without_items',  true,  'a memo with no article read'),
  ('seizure_item_number_gap',     true,  'article numbers jump: one may have been missed'),
  ('seizure_pages_joined',        true,  'pages were joined to a memo by inference'),
  ('witness_numbers_broken',      true,  'witness numbers jump: one may have been missed'),
  ('report_assumed_for_file',     true,  'the report a file belongs to was assumed'),
  ('supplement_without_original', true,  'a supplementary report without its first report'),
  ('llm_calls_failed',            true,  'some pages were not read by the language model'),
  ('page_illegible',              true,  'a page could not be read'),
  ('poor_page',                   true,  'a page was read poorly'),
  ('fewer_than_two_readings',     true,  'a page was read by one reader only'),
  ('ocr_engine_unavailable',      true,  'a reader was not available'),
  -- findings about the papers themselves: for the lawyer, not a doubt about the machine
  ('statement_after_report',      false, 'a fact of the papers: a statement dated after the report'),
  ('near_duplicate',              false, 'a fact of the papers: a page nearly repeats another; the two are linked'),
  ('offset_change',               false, 'a fact of the papers: the printed numbering changes'),
  ('printed_page_not_found',      false, 'a typed copy carries no printed page number'),
  ('section_flag',                false, 'a fact of the papers: a section written in an unusual way'),
  ('property_not_specified',      false, 'a fact of the papers: the property column says nothing'),
  ('index_anomaly',               false, 'a fact of the papers: the index repeats or skips a serial'),
  ('report_number_variants',      false, 'a fact of the papers: one report number written in two ways')
ON CONFLICT (kind) DO NOTHING;

CREATE VIEW v_issue_needing_person AS
SELECT i.* FROM issue i LEFT JOIN issue_kind_policy p ON p.kind = i.kind
WHERE i.status = 'open' AND coalesce(p.needs_person, i.severity = 'high');

-- The state of every label.
CREATE VIEW v_span_review AS
SELECT s.id AS span_id, s.book_id, s.code, s.start_page, s.end_page, s.parent_span_id,
       CASE WHEN s.confirmed_by IS NOT NULL THEN 'confirmed'
            WHEN s.code = 'X99' OR d.n > 0 THEN 'needs_person'
            ELSE 'auto' END AS review_state,
       CASE WHEN s.confirmed_by IS NOT NULL THEN NULL
            WHEN s.code = 'X99' THEN ARRAY['the page is unclassified (X99): no part could be named for it']::text[] || coalesce(d.reasons, '{}')
            ELSE d.reasons END AS review_reasons
FROM segment_span s
LEFT JOIN LATERAL (SELECT count(*) AS n, array_agg(i.description ORDER BY i.id) AS reasons
                   FROM v_issue_needing_person i WHERE i.span_id = s.id) d ON true;

-- A page still waits for a person when no accepted or confirmed label covers it, or a label on it needs a person.
CREATE VIEW check_pages_needing_a_person AS
SELECT p.book_id, p.file_page FROM page p
WHERE NOT EXISTS (SELECT 1 FROM v_span_review r WHERE r.book_id = p.book_id AND r.review_state IN ('confirmed', 'auto')
                    AND p.file_page BETWEEN r.start_page AND r.end_page)
   OR EXISTS (SELECT 1 FROM v_span_review r WHERE r.book_id = p.book_id AND r.review_state = 'needs_person'
                AND p.file_page BETWEEN r.start_page AND r.end_page);

-- Coverage, with the two new counts at the end (the earlier columns keep their meaning).
CREATE OR REPLACE VIEW v_coverage_confirmed AS
SELECT b.id AS book_id, b.case_id, b.file_name, b.page_count AS pages_in_book,
  (SELECT count(*) FROM page p WHERE p.book_id = b.id) AS page_rows,
  (SELECT count(*) FROM page p WHERE p.book_id = b.id AND EXISTS
     (SELECT 1 FROM segment_span s WHERE s.book_id = b.id AND s.confirmed_by IS NOT NULL AND s.code <> 'X99'
        AND p.file_page BETWEEN s.start_page AND s.end_page)) AS pages_confirmed,
  (SELECT count(*) FROM page p WHERE p.book_id = b.id AND EXISTS
     (SELECT 1 FROM segment_span s WHERE s.book_id = b.id AND p.file_page BETWEEN s.start_page AND s.end_page)) AS pages_covered,
  (SELECT count(*) FROM check_x99_not_empty x WHERE x.book_id = b.id) AS pages_in_x99,
  (SELECT count(*) FROM segment_span s WHERE s.book_id = b.id AND s.confirmed_by IS NULL) AS spans_unconfirmed,
  (SELECT count(*) FROM check_pages_needing_a_person n WHERE n.book_id = b.id) AS pages_needing_person,
  (SELECT count(*) FROM v_span_review r WHERE r.book_id = b.id AND r.review_state = 'needs_person') AS spans_needing_person,
  (SELECT count(*) FROM v_span_review r WHERE r.book_id = b.id AND r.review_state = 'auto') AS spans_accepted_automatically
FROM book b;

-- The finish gate. A file is finished when every page is covered, nothing is unclassified, no label needs a person, the
-- status board is complete and does not contradict the labels, and no issue that needs a person is open for the file.
-- It no longer asks that a person confirmed every label and every status.
CREATE OR REPLACE FUNCTION book_finish_gate() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE n_gap int; n_x99 int; n_need int; n_rows int; n_status int; n_bad_status int; n_issues int;
BEGIN
  IF NEW.state = 'finished' AND OLD.state IS DISTINCT FROM 'finished' THEN
    SELECT count(*) INTO n_rows FROM alip.page WHERE book_id = NEW.id;
    SELECT count(*) INTO n_gap FROM alip.check_pages_without_span WHERE book_id = NEW.id;
    SELECT count(*) INTO n_x99 FROM alip.check_x99_not_empty WHERE book_id = NEW.id;
    SELECT count(*) INTO n_need FROM alip.check_pages_needing_a_person WHERE book_id = NEW.id;
    SELECT count(*) INTO n_status FROM alip.check_missing_segment_status m
      WHERE m.charge_sheet_id IN (SELECT charge_sheet_id FROM alip.charge_sheet_extent WHERE book_id = NEW.id);
    SELECT (SELECT count(*) FROM alip.check_status_without_span s WHERE s.charge_sheet_id IN (SELECT charge_sheet_id FROM alip.charge_sheet_extent WHERE book_id = NEW.id))
         + (SELECT count(*) FROM alip.check_span_contradicts_status s WHERE s.charge_sheet_id IN (SELECT charge_sheet_id FROM alip.charge_sheet_extent WHERE book_id = NEW.id))
      INTO n_bad_status;
    SELECT count(*) INTO n_issues FROM alip.v_issue_needing_person WHERE book_id = NEW.id;
    IF n_rows <> NEW.page_count OR n_gap > 0 OR n_x99 > 0 OR n_need > 0 OR n_status > 0 OR n_bad_status > 0 OR n_issues > 0 THEN
      RAISE EXCEPTION 'book % cannot be finished: page rows %/%, pages without a span %, pages only in X99 %, pages whose label needs a person %, missing status rows %, statuses that contradict the spans %, open issues that need a person %',
        NEW.id, n_rows, NEW.page_count, n_gap, n_x99, n_need, n_status, n_bad_status, n_issues USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.finished_by IS NULL THEN
      RAISE EXCEPTION 'book % cannot be finished without finished_by', NEW.id USING ERRCODE = 'check_violation';
    END IF;
    NEW.finished_at := now();
  END IF;
  RETURN NEW;
END $$;
