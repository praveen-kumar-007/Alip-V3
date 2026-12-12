-- ALIP v3: the seizure list read memo by memo (user's decision of 1 December 2026, docs/DECISIONS.md D-25).
-- One row of `seizure` is one memo over all its pages. These columns hold what the memo's own heading and pages
-- say about it; nothing here is computed from another paper.
SET search_path = alip, public;

ALTER TABLE seizure
  ADD COLUMN memo_type text,        -- as the heading words it: "Seizure Memo", "Office Search Panchnama", "Search / Seizure Panchnama"
  ADD COLUMN start_page int,        -- FILE page on which the memo begins
  ADD COLUMN end_page int,          -- FILE page on which its run of pages ends
  ADD COLUMN number_source text,    -- where the number was read: 'memo_heading', or NULL when it was not read
  ADD COLUMN pages_note text;       -- pages that stand apart and were joined because their articles carry on the numbering
