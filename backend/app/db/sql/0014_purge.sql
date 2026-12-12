-- ALIP v3: deleting a PDF (book) or a whole case, at the user's request of 30 November 2026.
-- "When we delete any PDF the relevant data should also be deleted, so that there are no conflicts."
--
-- Two triggers exist to stop evidence being removed piecemeal: an OCR reading is never deleted, and a finished
-- book's spans, boundaries and statuses are frozen. A deliberate, complete deletion of a book by an administrator
-- is a different act: it removes the book AND everything derived from it in one transaction, and is recorded in
-- the audit log (which is never deleted). The service sets the transaction-local flag alip.purge = 'on' for that
-- one transaction; only then do the two triggers stand aside. Nothing else sets the flag.
SET search_path = alip, public;

CREATE OR REPLACE FUNCTION page_ocr_no_delete() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF current_setting('alip.purge', true) = 'on' THEN RETURN OLD; END IF;
  RAISE EXCEPTION 'page_ocr %: an OCR reading is never deleted', OLD.id USING ERRCODE = 'restrict_violation';
END $$;

CREATE OR REPLACE FUNCTION refuse_change_in_finished_book() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE b int; cs int;
BEGIN
  IF current_setting('alip.purge', true) = 'on' THEN
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
  END IF;
  IF TG_TABLE_NAME = 'segment_status' THEN
    cs := CASE WHEN TG_OP = 'DELETE' THEN OLD.charge_sheet_id ELSE NEW.charge_sheet_id END;
    SELECT e.book_id INTO b FROM alip.charge_sheet_extent e JOIN alip.book k ON k.id = e.book_id
      WHERE e.charge_sheet_id = cs AND k.state = 'finished' LIMIT 1;
  ELSE
    b := CASE WHEN TG_OP = 'DELETE' THEN OLD.book_id ELSE NEW.book_id END;
    PERFORM 1 FROM alip.book k WHERE k.id = b AND k.state = 'finished';
    IF NOT FOUND THEN b := NULL; END IF;
  END IF;
  IF b IS NOT NULL THEN
    RAISE EXCEPTION 'book % is finished: reopen it before changing its spans, boundaries or statuses', b USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
