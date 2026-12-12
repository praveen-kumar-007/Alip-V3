-- 0025 People (5 December 2026, docs/DECISIONS.md D-35).
--
-- The user's instruction: a name written short or spelt differently, when it is the same person, is treated as the same
-- person. The stage `people` groups the written names of a case by fixed rules (app/domain/names.py) and makes the
-- `person` rows itself; it is made again on every run. Where the rules cannot tell (an initial or a bare surname that
-- fits two people, two names whose middle names differ), they propose (person_merge_suggestion) and a PERSON decides.
-- The decision is kept here by the two names, not by person ids, because the machine's person rows are made afresh on
-- every run; the stage obeys it each time.
--
-- This changes the note of 0004 ("two similar names are never merged by the machine"): names the rules find to be one
-- person are now joined by the machine, each joining with its reason in person.notes; what is uncertain still waits for
-- a person.

CREATE TABLE person_name_decision (
  id serial PRIMARY KEY,
  case_id int NOT NULL REFERENCES court_case,
  name_a text NOT NULL,
  name_b text NOT NULL,
  decision text NOT NULL CHECK (decision IN ('same_person', 'different_people')),
  decided_by text NOT NULL,
  decided_at timestamptz NOT NULL DEFAULT now(),
  CHECK (name_a < name_b),
  UNIQUE (case_id, name_a, name_b)
);
