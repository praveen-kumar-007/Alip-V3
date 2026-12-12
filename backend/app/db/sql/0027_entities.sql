-- 0027 Places, banks, police stations, courts, offices and companies; the person behind each written name (6 December
-- 2026, docs/DECISIONS.md D-37).
--
-- The user's instruction: "in extraction add a layer that checks the tables, that the table entries are correct or not,
-- like 'V B Singh' or 'Vikash Bharti Singh': they are the same; if yes make them correct. Fix this problem with names of
-- persons, places, things, entities ... no need to run all the pages again, just fix this data only."
--
-- Nothing stored is overwritten. Every table keeps the words as the page wrote them (the proof). What is added:
--   * person_field_link: for every name field of every row, the person each written name stands for (stage `people`),
--     so a screen can show the person's canonical name beside the as-written words, also where a field names two people;
--   * entity / entity_variant: the places, police stations, courts, banks, bank branches, offices and companies the rows
--     name, grouped by fixed rules (app/domain/entities.py, stage `entities`) with the reason of every joining;
--   * entity_merge_suggestion: two groups the rules could not tell apart, for a PERSON to decide;
--   * entity_name_decision: that person's decision, kept by kind and the two names (the machine's entity rows are made
--     afresh on every run) and obeyed on every later run, as person_name_decision is for people (0025).
-- Everything the stages make here is made again on every run; a person's decisions are never touched by a stage.
SET search_path = alip, public;

CREATE TABLE person_field_link (
  id serial PRIMARY KEY,
  case_id int NOT NULL REFERENCES court_case ON DELETE CASCADE,
  tbl text NOT NULL,                     -- the table of the row ("charge_sheet_accused", "seizure" ...)
  row_id int NOT NULL,
  col text NOT NULL,                     -- the column holding the written name ("name", "seized_from_as_written" ...)
  ord int NOT NULL DEFAULT 0,            -- the n-th name written in the field ("1) Shri A ..., 2) Shri B ...")
  written_name text NOT NULL,            -- the name as cleaned from the field ("Shri V.B. Singh" -> "V. B. Singh")
  person_id int NOT NULL REFERENCES person ON DELETE CASCADE,
  created_by text NOT NULL,
  UNIQUE (tbl, row_id, col, ord)
);
CREATE INDEX ON person_field_link (case_id);
CREATE INDEX ON person_field_link (person_id);

CREATE TABLE entity (
  id serial PRIMARY KEY,
  case_id int NOT NULL REFERENCES court_case ON DELETE CASCADE,
  kind text NOT NULL CHECK (kind IN ('place','police_station','court','bank','bank_branch','organisation','office')),
  canonical_name text NOT NULL CHECK (length(btrim(canonical_name)) > 0),   -- always one of the forms the papers write
  created_by text NOT NULL,
  notes text,                            -- why the other spellings were joined
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON entity (case_id, kind);

-- every place a row writes the entity, with the row and column it stands in, and its file and page where the row has one
CREATE TABLE entity_variant (
  id serial PRIMARY KEY,
  entity_id int NOT NULL REFERENCES entity ON DELETE CASCADE,
  written_name text NOT NULL,            -- as written in the row
  tbl text NOT NULL,
  row_id int NOT NULL,
  col text NOT NULL,
  book_id int REFERENCES book ON DELETE CASCADE,
  page_ref int CHECK (page_ref IS NULL OR page_ref >= 1),
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (entity_id, tbl, row_id, col)
);
CREATE INDEX ON entity_variant (tbl, row_id);

CREATE TABLE entity_merge_suggestion (
  id serial PRIMARY KEY,
  entity_a int NOT NULL REFERENCES entity ON DELETE CASCADE,
  entity_b int NOT NULL REFERENCES entity ON DELETE CASCADE,
  score numeric(4,3) NOT NULL,
  reason text NOT NULL,
  CHECK (entity_a < entity_b),
  UNIQUE (entity_a, entity_b)
);

CREATE TABLE entity_name_decision (
  id serial PRIMARY KEY,
  case_id int NOT NULL REFERENCES court_case ON DELETE CASCADE,
  kind text NOT NULL,
  name_a text NOT NULL,
  name_b text NOT NULL,
  decision text NOT NULL CHECK (decision IN ('same_entity', 'different_entities')),
  decided_by text NOT NULL CHECK (decided_by !~ '^(system|rule|ml|llm):'),   -- a person, never a machine
  decided_at timestamptz NOT NULL DEFAULT now(),
  CHECK (name_a < name_b),
  UNIQUE (case_id, kind, name_a, name_b)
);

-- Two rows of the case give a different bank for the same account number, or a different place for the same seizure
-- memo: one of the two readings (or the paper) is wrong, and the machine cannot tell which. A person looks.
INSERT INTO issue_kind_policy (kind, needs_person, why) VALUES
  ('entity_value_conflict', true, 'two rows give a different bank or place for the same account or memo')
ON CONFLICT (kind) DO NOTHING;
