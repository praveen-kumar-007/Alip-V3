-- ALIP v3: what is said of a charge sheet beside its number (decision D-50, 10 December 2026; the user: "this 2121/02 is
-- the court case number not the charge sheet number").
--   court_case_no  the number the COURT gave the case of that charge sheet (CC 2121/02). Never its own number.
--   sent_up        a person this charge sheet sends for trial, as worked out from all the files together (D-49).
-- A table of its own: no existing table and no existing row is touched.
SET search_path = alip, public;

CREATE TABLE charge_sheet_note (
  id              serial PRIMARY KEY,
  charge_sheet_id int  NOT NULL REFERENCES charge_sheet(id) ON DELETE CASCADE,
  kind            text NOT NULL CHECK (kind IN ('court_case_no', 'sent_up')),
  value           text NOT NULL CHECK (length(btrim(value)) > 0),
  book_id         int  REFERENCES book(id) ON DELETE SET NULL,
  file_page       int  CHECK (file_page >= 1),
  quote           text,
  created_by      text NOT NULL,
  created_at      timestamptz NOT NULL DEFAULT now(),
  UNIQUE (charge_sheet_id, kind, value)
);
CREATE INDEX ON charge_sheet_note (charge_sheet_id);
