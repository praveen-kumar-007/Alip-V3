"""One-off generator for app/db/sql/0005_extraction.sql.

Field names come from architecture chapter 12 (the 'Fields' row of each of the 23 parts) and the table
names from chapter 13.4. The generated SQL file is committed and is the thing the migration runs; this
script is kept only so a reviewer can see how the file was produced. Do not re-run it after the
migration has been applied anywhere: change the schema with a new migration instead.
"""

from pathlib import Path

# (table, part(s), fed by, specific columns, extra table constraint)
TABLES: list[tuple[str, str, str, str, str]] = [
    ("complainant", "5", "M02, M11",
     "person_id int REFERENCES person, person_name text NOT NULL, capacity text, organisation text, "
     "authority_doc text, address text", ""),
    ("fir_section", "6, 7", "M03",
     "fir_id int NOT NULL REFERENCES fir, act text NOT NULL, section text NOT NULL, "
     "section_as_written text NOT NULL", ""),
    ("charge_sheet_offence", "7", "M06",
     "act text NOT NULL, section text NOT NULL, section_as_written text NOT NULL, in_fir boolean, "
     "added_or_dropped text NOT NULL DEFAULT 'unknown' CHECK (added_or_dropped IN ('added','dropped','unchanged','unknown')), "
     "accused_person_id int REFERENCES person, flag text", ""),
    ("charge_sheet_accused", "8, 9", "M04, M05",
     "person_id int REFERENCES person, list text NOT NULL CHECK (list IN ('SENT_UP','NOT_SENT_UP')), "
     "no_in_sheet text, name text NOT NULL, alias text, relative text, age text, occupation text, address text, "
     "arrest_dt text, custody_status text, remand_dates text, bail_details text, sections text, reason text, "
     "proof_of_effort text",
     "CHECK (list <> 'NOT_SENT_UP' OR reason IS NOT NULL)"),
    ("charge_sheet_property", "10", "M10 (+M23, M25)",
     "item text NOT NULL, quantity text, found_from text, found_on text, found_by text, sent_to text, "
     "source_memo text, is_not_stated boolean NOT NULL DEFAULT false", ""),
    ("charge_sheet_witness", "11", "M08",
     "person_id int REFERENCES person, lw_no text NOT NULL, name text NOT NULL, role text, address_or_post text, "
     "subject text, pw_no text, statement_ref text", ""),
    ("fact_event", "12", "M07",
     "event_date date, event_date_as_written text, actor text, act text NOT NULL, amount numeric(18,2), "
     "amount_label text, instrument text, role text", ""),
    ("statement", "13", "M14, M15, M16, M17",
     "kind text NOT NULL CHECK (kind IN ('161','164','accused','other')), maker text NOT NULL, "
     "maker_person_id int REFERENCES person, recorded_on date, recorded_on_as_written text, recorded_by text, "
     "place text, start_page int, end_page int, full_text text, withheld_portion text", ""),
    ("statement_mention", "13", "M14-M17",
     "statement_id int NOT NULL REFERENCES statement, person_name text NOT NULL, person_id int REFERENCES person, "
     "sentence text NOT NULL", ""),
    ("expert_report", "14", "M26, M27",
     "report_kind text NOT NULL CHECK (report_kind IN ('request','opinion','audit','other')), author text, "
     "designation text, report_date date, report_no text, conclusion text, is_government_expert boolean, "
     "start_page int, end_page int", ""),
    ("expert_report_item", "14", "M26, M27",
     "expert_report_id int NOT NULL REFERENCES expert_report, item text NOT NULL, question text", ""),
    ("electronic_certificate", "15", "M29A",
     "record text NOT NULL, certifier text, designation text, device_or_system text, cert_date date, "
     "found boolean NOT NULL DEFAULT true, searched text",
     "CHECK (found OR searched IS NOT NULL)"),
    ("panchnama", "16", "M21, M22, M23, M24",
     "kind text NOT NULL CHECK (kind IN ('spot','search','seizure','specimen_signature','other')), memo_no text, "
     "memo_date date, memo_date_time_as_written text, place text, source_person text, observations text, "
     "sealed text, sent_to text, by_other_agency text, seizure_id int REFERENCES seizure, start_page int, end_page int", ""),
    ("panch", "16", "M21-M24",
     "panchnama_id int REFERENCES panchnama, seizure_id int REFERENCES seizure, person_id int REFERENCES person, "
     "name text NOT NULL, address text",
     "CHECK (panchnama_id IS NOT NULL OR seizure_id IS NOT NULL)"),
    ("custody_event", "17", "M04, M18, M19, M30",
     "event text NOT NULL CHECK (event IN ('arrest','remand_police','remand_judicial','remand_refused',"
     "'transfer_warrant','production_warrant','production','bail_application','bail_order','release','other')), "
     "person_id int REFERENCES person, person_name text NOT NULL, event_date date, event_date_time_as_written text, "
     "crime_no text, authority text, days int, order_event_id int REFERENCES custody_event", ""),
    ("custody_movement", "16", "M25",
     "receipt_no text, receipt_date date, article text NOT NULL, deposited_with text, withdrawn_for text, "
     "seized_item_id int REFERENCES seized_item, referred_only boolean NOT NULL DEFAULT false", ""),
    ("identification_parade", "18", "M31",
     "parade_date date, conducted_by text, suspect text, dummies int, result text, "
     "is_request_only boolean NOT NULL DEFAULT false", ""),
    ("identification_parade_witness", "18", "M31",
     "parade_id int NOT NULL REFERENCES identification_parade, witness_name text NOT NULL, "
     "person_id int REFERENCES person, identified boolean", ""),
    ("medical_examination", "19", "M20",
     "doc_kind text NOT NULL CHECK (doc_kind IN ('requisition','report')), person_name text NOT NULL, "
     "person_id int REFERENCES person, examined_on date, doctor text, purpose text, findings text", ""),
    ("case_diary_entry", "20", "M32",
     "diary_no text, entry_date date, summary text NOT NULL, persons text", ""),
    ("annexure_document", "21", "M11, M12, M13, M28",
     "doc_type text NOT NULL, title text NOT NULL, mark text, doc_date date, author text, numbers text, "
     "amount numeric(18,2), start_page int, end_page int, mentioned_only boolean NOT NULL DEFAULT false", ""),
    ("sanction", "22", "M29B",
     "accused text, authority text, sanction_date date, offences text, found boolean NOT NULL DEFAULT true, "
     "searched text",
     "CHECK (found OR searched IS NOT NULL)"),
]

PROOF = """  -- proof: where the value came from. A row without a span and a page is refused.
  span_id int NOT NULL REFERENCES segment_span,
  book_id int NOT NULL REFERENCES book,
  page_ref int NOT NULL CHECK (page_ref >= 1),          -- FILE page, never the printed page
  region text NOT NULL DEFAULT 'full' CHECK (region IN ('full','top','bottom')),
  value_as_written text NOT NULL CHECK (length(btrim(value_as_written)) > 0),  -- the exact words on the page
  value_normalised text,
  confidence numeric(4,3) CHECK (confidence BETWEEN 0 AND 1),
  created_by text NOT NULL,                             -- 'rule:<name>', 'llm:<model>' or a username
  confirmed_by text, confirmed_at timestamptz,
  superseded_by int,                                    -- nothing is overwritten: a correction is a new row
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (confirmed_by IS NULL OR (confirmed_at IS NOT NULL AND confirmed_by !~ '^(system|rule|ml|llm):'))"""

HEADER = """-- ALIP v3: the extraction tables for the 23 parts (architecture chapters 12 and 13.4).
-- One table per part. Column names are the 'Fields' of each part in chapter 12; nothing else is added
-- except the proof columns that section 9.7 requires on every extracted row.
-- Parts 1 to 4 and 23 live in document_index_item, page, charge_sheet and its satellite tables.
-- GENERATED by backend/scripts/gen_extraction_sql.py; change the schema by a new migration, never in place.
SET search_path = alip, public;

-- Part 6: FIR particulars are columns of fir itself.
ALTER TABLE fir
  ADD COLUMN fir_date_time_as_written text,
  ADD COLUMN offence_date_from date, ADD COLUMN offence_date_to date,
  ADD COLUMN place text, ADD COLUMN amount numeric(18,2), ADD COLUMN amount_as_written text,
  ADD COLUMN sent_to_magistrate text, ADD COLUMN delay_days int,
  ADD COLUMN span_id int REFERENCES segment_span, ADD COLUMN book_id int REFERENCES book, ADD COLUMN page_ref int,
  ADD COLUMN value_as_written text, ADD COLUMN created_by text,
  ADD COLUMN confirmed_by text, ADD COLUMN confirmed_at timestamptz;
"""


def split_columns(cols: str) -> list[str]:
    """Split on top-level commas only (commas inside CHECK (...) lists stay)."""
    parts, depth, cur = [], 0, ""
    for ch in cols:
        depth += ch == "("
        depth -= ch == ")"
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    parts.append(cur.strip())
    return parts


def main() -> None:
    out = [HEADER]
    names = []
    for name, part, fed, cols, extra in TABLES:
        body = ",\n".join("  " + p for p in split_columns(cols))
        tail = f",\n  {extra}" if extra else ""
        out.append(
            f"-- Part {part}. Fed by {fed}.\n"
            f"CREATE TABLE {name} (\n  id serial PRIMARY KEY,\n"
            f"  case_id int NOT NULL REFERENCES court_case,\n"
            f"  charge_sheet_id int REFERENCES charge_sheet,\n{body},\n{PROOF}{tail}\n);\n"
            f"ALTER TABLE {name} ADD FOREIGN KEY (superseded_by) REFERENCES {name};\n"
            f"CREATE INDEX ON {name} (case_id, charge_sheet_id);\nCREATE INDEX ON {name} (span_id);\n"
        )
        names.append(name)
    union = "\nUNION ALL\n".join(
        f"SELECT '{n}' AS tbl, e.id, e.span_id, e.page_ref FROM {n} e JOIN segment_span s ON s.id = e.span_id "
        f"WHERE e.book_id <> s.book_id OR e.page_ref NOT BETWEEN s.start_page AND s.end_page"
        for n in names
    )
    out.append(
        "-- Zero-row check: every extracted value must cite a page that lies inside the span it names.\n"
        f"CREATE VIEW check_fact_page_outside_span AS\n{union};\n"
    )
    counts = "\nUNION ALL\n".join(
        f"SELECT '{n}' AS tbl, case_id, charge_sheet_id, count(*) AS rows_total, "
        f"count(*) FILTER (WHERE confirmed_by IS NOT NULL) AS rows_confirmed FROM {n} "
        f"WHERE superseded_by IS NULL GROUP BY case_id, charge_sheet_id"
        for n in names
    )
    out.append(f"CREATE VIEW v_extraction_counts AS\n{counts};\n")
    target = Path(__file__).resolve().parents[1] / "app" / "db" / "sql" / "0005_extraction.sql"
    target.write_text("\n".join(out), encoding="utf-8", newline="\n")
    print(f"{len(names)} tables written to {target}")


if __name__ == "__main__":
    main()
