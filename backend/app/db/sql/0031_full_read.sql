-- ALIP v3: the seizure item check by a FULL READ of the case (decision D-45, the user's instruction of 8 December 2026:
-- "apply option B, Opus high, and remove ALIP rules for now; complete the tally search with Claude Opus high for all
-- seizure memos; do not start it by itself").
--
-- Claude Opus (high effort) reads EVERY page of the case, in parts, once for each seizure memo, and lists where each
-- article is (the document itself), where it is only mentioned, and the near misses. Then each article with places is
-- read once more with those pages and their scans and given its position under rules R1-R9. ALIP's own page search and
-- its key and date checks are not used; the only checks kept are proof: the quoted words must stand on the cited page,
-- and a paper a person rejected for an article is never accepted for it.
SET search_path = alip, public;

ALTER TABLE seizure_check_run ADD COLUMN method text NOT NULL DEFAULT 'rules_search'
  CHECK (method IN ('rules_search', 'full_read'));

ALTER TABLE llm_call DROP CONSTRAINT llm_call_purpose_check;
ALTER TABLE llm_call ADD CONSTRAINT llm_call_purpose_check
  CHECK (purpose IN ('read_page','classify_pages','extract_parts','seizure_items','seizure_check','seizure_locate'));

COMMENT ON COLUMN seizure_check_run.method IS
  'rules_search: ALIP chose the pages (D-44); full_read: Claude read every page of the case (D-45)';
