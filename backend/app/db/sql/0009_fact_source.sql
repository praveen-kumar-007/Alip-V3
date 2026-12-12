-- ALIP v3: proof for values that live as COLUMNS of charge_sheet and fir (parts 3, 4, 6 and 23).
-- The extraction tables of 0005 carry their proof on every row. A header field such as charge_sheet.report_date
-- is one column, so its proof is kept here: one row per field per reading, with the page and the exact words.
-- Two readings of the same field that differ are BOTH kept (nothing is overwritten); the difference raises an issue.
SET search_path = alip, public;

CREATE TABLE fact_source (
  id serial PRIMARY KEY,
  case_id int NOT NULL REFERENCES court_case,
  entity text NOT NULL CHECK (entity IN ('charge_sheet','fir')),
  entity_id int NOT NULL,
  field text NOT NULL,
  span_id int NOT NULL REFERENCES segment_span,
  book_id int NOT NULL REFERENCES book,
  page_ref int NOT NULL CHECK (page_ref >= 1),
  value_as_written text NOT NULL CHECK (length(btrim(value_as_written)) > 0),
  value_normalised text,
  confidence numeric(4,3) CHECK (confidence BETWEEN 0 AND 1),
  created_by text NOT NULL,
  confirmed_by text, confirmed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (confirmed_by IS NULL OR (confirmed_at IS NOT NULL AND confirmed_by !~ '^(system|rule|ml|llm):')),
  UNIQUE (entity, entity_id, field, book_id, page_ref, value_as_written)
);
CREATE INDEX ON fact_source (entity, entity_id, field);

-- Zero-row check: a header field that two pages give differently and nobody has settled.
CREATE VIEW check_header_field_conflict AS
SELECT entity, entity_id, field, count(DISTINCT value_normalised) AS readings
FROM fact_source WHERE value_normalised IS NOT NULL
GROUP BY entity, entity_id, field
HAVING count(DISTINCT value_normalised) > 1 AND count(*) FILTER (WHERE confirmed_by IS NOT NULL) = 0;
