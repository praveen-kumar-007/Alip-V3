-- ALIP v3: which charge sheets the uploaded files hold, worked out from all of them together (decision D-49, the user's
-- instruction of 10 December 2026: several PDFs at a time, and main and supplementary without any intervention).
-- A job of its own for the case, after every charge sheet file of the upload has been read and before any accused or
-- witness is stored. Only the words allowed in two columns change here: no row is touched.
SET search_path = alip, public;

ALTER TABLE job DROP CONSTRAINT job_kind_check;
ALTER TABLE job ADD CONSTRAINT job_kind_check CHECK (kind IN ('pipeline','retally','reindex','export','seizure_check','charge_sheets'));

ALTER TABLE llm_call DROP CONSTRAINT llm_call_purpose_check;
ALTER TABLE llm_call ADD CONSTRAINT llm_call_purpose_check
  CHECK (purpose IN ('read_page','classify_pages','extract_parts','seizure_items','seizure_check','seizure_locate','charge_sheets'));
