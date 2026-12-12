-- The spelling of a person's name chosen by a person of the office (D-42, user's request of 6 December 2026:
-- "ketan seth to ketan sheth"). The papers keep their words as written; the person row of the case takes the chosen
-- name on every later grouping (stage people), because a choice is kept by a written name of the person.
SET search_path = alip, public;

CREATE TABLE person_name_choice (
  id            bigserial PRIMARY KEY,
  case_id       bigint NOT NULL REFERENCES court_case(id),
  written_name  text   NOT NULL CHECK (length(btrim(written_name)) > 0),
  chosen_name   text   NOT NULL CHECK (length(btrim(chosen_name)) BETWEEN 1 AND 200),
  reason        text,
  decided_by    text   NOT NULL CHECK (decided_by !~ '^(system|rule|ml|llm):'),   -- a person, never a machine
  decided_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (case_id, written_name)
);
COMMENT ON TABLE person_name_choice IS
  'A person of the office chose how a person''s name is spelt (D-42). Kept by a written form of the name; obeyed by stage people on every run.';
