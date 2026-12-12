-- ALIP v3: M33 as a segment, and the index tally (steps 3 and 4 of the work agreed on 1 December 2026; D-26, D-28).
SET search_path = alip, public;

-- M33 is ONE segment of the status board: the police handover of additional documents, given later, for papers the
-- seizure list names and the first charge sheet did not contain (user's statement of 1 December 2026). M29A and M29B
-- stay separate, so the board has 34 required rows. M33A-M33M remain the KIND of each thing handed over.
INSERT INTO segment_code (code, family, side, name, part_nos, is_required, in_form_column)
VALUES ('M33', 'M', 'report', 'Police handover of additional documents', '{1,21}', true, false)
ON CONFLICT (code) DO NOTHING;

-- The handover's papers lie in files of their own (the additional uploads), not among the pages of the charge sheet,
-- so M33 has no span of its own there. PRESENT / PARTIAL for M33 rests on an additional upload made for that report
-- instead of on a span; every other code is checked exactly as before.
CREATE OR REPLACE VIEW check_status_without_span AS
SELECT st.charge_sheet_id, st.code, st.status FROM segment_status st
JOIN status_value v USING (status) JOIN segment_code c ON c.code = st.code
WHERE v.needs_span = 'yes' AND NOT c.in_form_column
  AND NOT EXISTS (SELECT 1 FROM segment_span s WHERE s.charge_sheet_id = st.charge_sheet_id AND s.code = st.code)
  AND NOT (st.code = 'M33' AND EXISTS (SELECT 1 FROM book b WHERE b.kind = 'supplementary' AND b.for_charge_sheet_id = st.charge_sheet_id));

-- The index tally: where each paper the index lists was found among the uploaded files, and how it was found.
ALTER TABLE document_index_item
  ADD COLUMN found_result text CHECK (found_result IN ('FOUND', 'PROBABLE', 'NOT_FOUND')),
  ADD COLUMN found_book_id int REFERENCES book,
  ADD COLUMN found_page int,
  ADD COLUMN found_page_end int,
  ADD COLUMN found_how text;          -- the reason, in words: "seizure memo of the same number", "statement of the same person, same date"
