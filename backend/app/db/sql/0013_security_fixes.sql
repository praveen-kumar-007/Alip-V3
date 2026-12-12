-- ALIP v3: changes made after the security review of 30 November 2026 (docs/reviews/security_review.md).
SET search_path = alip, public;

-- M4. The audit hash used at::text, which depends on the session's time zone: the same row hashed differently
-- from a session in another zone, so the check reported every row broken. The time is now hashed as an integer
-- count of microseconds since 1970 (the same in every session), and each field is length-prefixed so that a '|'
-- inside a value cannot shift the boundaries.
CREATE FUNCTION audit_row_hash(prev text, at timestamptz, actor text, action text, entity text, entity_id text,
                               case_id int, before jsonb, after jsonb) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT encode(sha256(convert_to(
    (SELECT string_agg(length(v)::text || ':' || v, '|' ORDER BY i) FROM unnest(ARRAY[
       coalesce(prev, ''), (extract(epoch FROM at) * 1000000)::bigint::text, actor, action, entity, coalesce(entity_id, ''),
       coalesce(case_id::text, ''), coalesce(before::text, ''), coalesce(after::text, '')]) WITH ORDINALITY AS t(v, i)),
    'UTF8')), 'hex')
$$;

CREATE OR REPLACE FUNCTION audit_log_chain() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE last_hash text;
BEGIN
  PERFORM pg_advisory_xact_lock(727274001);
  SELECT row_hash INTO last_hash FROM alip.audit_log ORDER BY id DESC LIMIT 1;
  NEW.at := clock_timestamp();
  NEW.prev_hash := last_hash;
  NEW.row_hash := alip.audit_row_hash(last_hash, NEW.at, NEW.actor, NEW.action, NEW.entity, NEW.entity_id, NEW.case_id, NEW.before, NEW.after);
  RETURN NEW;
END $$;

CREATE OR REPLACE VIEW check_audit_chain_broken AS
SELECT a.id FROM audit_log a
LEFT JOIN LATERAL (SELECT row_hash FROM audit_log p WHERE p.id < a.id ORDER BY p.id DESC LIMIT 1) prev ON true
WHERE a.prev_hash IS DISTINCT FROM prev.row_hash
   OR a.row_hash <> audit_row_hash(prev.row_hash, a.at, a.actor, a.action, a.entity, a.entity_id, a.case_id, a.before, a.after);

-- H5. A finished book could still be changed (its only span rejected) and stayed "finished". While a book is
-- finished, its spans, its report boundaries and the statuses of its reports cannot be changed; an administrator
-- reopens the book first (that is audited).
CREATE FUNCTION refuse_change_in_finished_book() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE b int; cs int;
BEGIN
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
CREATE TRIGGER span_frozen_when_finished BEFORE INSERT OR UPDATE OR DELETE ON segment_span FOR EACH ROW EXECUTE FUNCTION refuse_change_in_finished_book();
CREATE TRIGGER extent_frozen_when_finished BEFORE INSERT OR UPDATE OR DELETE ON charge_sheet_extent FOR EACH ROW EXECUTE FUNCTION refuse_change_in_finished_book();
CREATE TRIGGER status_frozen_when_finished BEFORE INSERT OR UPDATE OR DELETE ON segment_status FOR EACH ROW EXECUTE FUNCTION refuse_change_in_finished_book();

-- M5 (part). An OCR reading could be replaced by deleting it and inserting another. Readings are not deleted.
CREATE FUNCTION page_ocr_no_delete() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'page_ocr %: an OCR reading is never deleted', OLD.id USING ERRCODE = 'restrict_violation';
END $$;
CREATE TRIGGER page_ocr_no_delete_trg BEFORE DELETE ON page_ocr FOR EACH ROW EXECUTE FUNCTION page_ocr_no_delete();
