-- ALIP v3: changes made after the adversarial review of 30 November 2026 (docs/reviews/adversarial_review.md).
SET search_path = alip, public;

-- C3. A memo can write the same item number twice. The unique index on (memo, item number) made the reader
-- skip the second line silently. Both lines are now stored as written and an issue is raised; a person decides.
DROP INDEX seized_item_identity;
CREATE INDEX seized_item_by_memo ON seized_item (seizure_id, item_no_as_written);

-- L6. "No words were read" is not the same as "blank": a photograph or a handwritten page also reads as no
-- words. A page is blank only if it also carries (almost) no ink.
ALTER TABLE page ADD COLUMN ink_ratio numeric(6,5);     -- share of dark pixels in the 50-dpi greyscale render

-- H1. The finish gate asked only for coverage. A book is finished when ALSO: no status of its reports contradicts
-- its spans, every status of its reports was confirmed by a person, and no high-severity issue of the book is open.
CREATE OR REPLACE FUNCTION book_finish_gate() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE n_gap int; n_x99 int; n_unconf int; n_rows int; n_status int; n_bad_status int; n_status_unconf int; n_issues int;
BEGIN
  IF NEW.state = 'finished' AND OLD.state IS DISTINCT FROM 'finished' THEN
    SELECT count(*) INTO n_rows FROM alip.page WHERE book_id = NEW.id;
    SELECT count(*) INTO n_gap FROM alip.check_pages_without_span WHERE book_id = NEW.id;
    SELECT count(*) INTO n_x99 FROM alip.check_x99_not_empty WHERE book_id = NEW.id;
    SELECT count(*) INTO n_unconf FROM alip.check_pages_not_confirmed WHERE book_id = NEW.id;
    SELECT count(*) INTO n_status FROM alip.check_missing_segment_status m
      WHERE m.charge_sheet_id IN (SELECT charge_sheet_id FROM alip.charge_sheet_extent WHERE book_id = NEW.id);
    SELECT (SELECT count(*) FROM alip.check_status_without_span s WHERE s.charge_sheet_id IN (SELECT charge_sheet_id FROM alip.charge_sheet_extent WHERE book_id = NEW.id))
         + (SELECT count(*) FROM alip.check_span_contradicts_status s WHERE s.charge_sheet_id IN (SELECT charge_sheet_id FROM alip.charge_sheet_extent WHERE book_id = NEW.id))
      INTO n_bad_status;
    SELECT count(*) INTO n_status_unconf FROM alip.segment_status st
      WHERE st.confirmed_by IS NULL AND st.charge_sheet_id IN (SELECT charge_sheet_id FROM alip.charge_sheet_extent WHERE book_id = NEW.id);
    SELECT count(*) INTO n_issues FROM alip.issue WHERE book_id = NEW.id AND status = 'open' AND severity = 'high';
    IF n_rows <> NEW.page_count OR n_gap > 0 OR n_x99 > 0 OR n_unconf > 0 OR n_status > 0 OR n_bad_status > 0 OR n_status_unconf > 0 OR n_issues > 0 THEN
      RAISE EXCEPTION 'book % cannot be finished: page rows %/%, pages without a span %, pages only in X99 %, pages without a confirmed span %, missing status rows %, statuses that contradict the spans %, statuses not confirmed by a person %, open high-severity issues %',
        NEW.id, n_rows, NEW.page_count, n_gap, n_x99, n_unconf, n_status, n_bad_status, n_status_unconf, n_issues USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.finished_by IS NULL THEN
      RAISE EXCEPTION 'book % cannot be finished without finished_by', NEW.id USING ERRCODE = 'check_violation';
    END IF;
    NEW.finished_at := now();
  END IF;
  RETURN NEW;
END $$;
