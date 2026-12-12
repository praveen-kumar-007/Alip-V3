-- ALIP v3: the seizure item check "ALIP gathers, Claude decides" (decision D-46, the user's instruction of 10 December
-- 2026: "first give it to ALIP, and for the reasoning use Claude; loosen the ALIP rules so that the files get through;
-- search only 5 articles of the memo at once; Opus, high effort").
--
-- ALIP's loose rules gather the pages of each article (app/pipeline/loose_search.py); Claude Opus reads the pages of
-- five articles of one memo at a time, with the list of all papers of the case, and may ask for papers that were not
-- gathered; every article with a place is then read again by itself under rules R1-R9. Only the word allowed in the
-- column `method` changes here: no row is touched.
SET search_path = alip, public;

ALTER TABLE seizure_check_run DROP CONSTRAINT seizure_check_run_method_check;
ALTER TABLE seizure_check_run ADD CONSTRAINT seizure_check_run_method_check CHECK (method IN ('rules_search', 'full_read', 'gathered'));

COMMENT ON COLUMN seizure_check_run.method IS
  'rules_search: ALIP chose the pages (D-44); full_read: Claude read every page of the case (D-45); gathered: ALIP gathered pages by loose rules, Claude read and decided (D-46)';
