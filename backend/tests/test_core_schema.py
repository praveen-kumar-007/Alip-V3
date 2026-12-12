"""Prompts Step 2: the tested core of Appendix C, replayed on PostgreSQL 16.

Runs against a database migrated to revision 0002 ONLY (core + seed), so what is proved here is the
schema exactly as the specification printed it.

The original run_tests.sh and test_*.sql fixture files were NOT supplied with the specification. The
fixtures below are REBUILT from the prose of chapters 15 and 17 and the logs of Appendix D, and the
expected results are the Appendix D logs themselves. All of it is SYNTHETIC sample data.
"""

from __future__ import annotations

from typing import Any

import psycopg
import pytest
from sqlalchemy import Engine, text

from app.db.sqlfiles import run_script

pytestmark = pytest.mark.core


def q(engine: Engine, sql: str, **p: Any) -> list[tuple]:
    with engine.begin() as c:
        return [tuple(r) for r in c.execute(text(sql), p).all()]


def run(engine: Engine, sql: str) -> None:
    with engine.begin() as c:
        run_script(c, sql)


def summary(engine: Engine) -> dict[str, int]:
    return dict(q(engine, "SELECT chk, rows_found FROM check_summary"))


# --------------------------------------------------------------------------- counts
def test_counts_25_tables_17_views_54_codes_33_required(core_engine: Engine) -> None:
    tables = q(core_engine, "SELECT count(*) FROM information_schema.tables WHERE table_schema='alip' AND table_type='BASE TABLE'")
    views = q(core_engine, "SELECT count(*) FROM information_schema.views WHERE table_schema='alip'")
    assert tables[0][0] == 25
    assert views[0][0] == 17
    assert q(core_engine, "SELECT count(*) FROM segment_code")[0][0] == 54
    assert dict(q(core_engine, "SELECT family, count(*) FROM segment_code GROUP BY family")) == {"M": 47, "X": 7}
    assert q(core_engine, "SELECT count(*) FROM segment_code WHERE is_required")[0][0] == 33
    required = {r[0] for r in q(core_engine, "SELECT code FROM segment_code WHERE is_required")}
    assert "M29" not in required and {"M29A", "M29B"} <= required
    assert not any(c.startswith(("M33", "X")) for c in required)
    assert {r[0] for r in q(core_engine, "SELECT code FROM segment_code WHERE in_form_column")} == {
        "M04", "M05", "M06", "M07", "M08", "M10"}
    assert q(core_engine, "SELECT count(*) FROM segment_code WHERE side='supplied'")[0][0] == 13
    assert [r[0] for r in q(core_engine, "SELECT status FROM status_value ORDER BY 1")] == sorted(
        ["PRESENT", "PARTIAL", "ERROR", "LATE", "MISSING", "NA", "MISFILED", "NOT_REPEATED", "COPY_ONLY"])


# --------------------------------------------------------------------------- sample case (chapter 15.2)
SAMPLE = """
INSERT INTO court_case (id, label) VALUES (1, 'SAMPLE-SYNTHETIC');
INSERT INTO fir (id, case_id, fir_no) VALUES (1, 1, 'I-CR 93/02');
INSERT INTO charge_sheet (id, fir_id, label, report_no, report_date, report_type)
  VALUES (1, 1, 'CS 116/02', '116/02', '2002-12-10', 'original');
INSERT INTO charge_sheet (id, fir_id, label, report_no, report_date, report_type, supplements_id, chain_seq)
  VALUES (2, 1, 'CS 33/03', '33/03', '2003-03-24', 'supplementary', 1, 2);
INSERT INTO book (id, case_id, kind, file_name, sha256, page_count) VALUES (1, 1, 'chargesheet', '1.pdf', 'hash-book-1', 10);
INSERT INTO page (book_id, file_page) SELECT 1, g FROM generate_series(1, 10) g;
-- five spans; page 4 is in two (top and bottom); page 10 is left out on purpose
INSERT INTO segment_span (id, charge_sheet_id, book_id, code, start_page, end_page, region) VALUES
 (1, 1, 1, 'M01', 1, 1, 'full'), (2, 1, 1, 'M02', 2, 4, 'top'), (3, 1, 1, 'M03', 4, 5, 'bottom'),
 (4, 1, 1, 'M14', 6, 8, 'full'), (5, 1, 1, 'M23', 9, 9, 'full');
-- CS 116/02 gets all 33 statuses; CS 33/03 gets none
INSERT INTO segment_status (charge_sheet_id, code, status)
SELECT 1, code, CASE WHEN code IN ('M01','M02','M03','M14','M23') OR in_form_column THEN 'PRESENT'
                     WHEN code IN ('M09','M15') THEN 'MISSING' ELSE 'NA' END
FROM segment_code WHERE family = 'M' AND is_required;
SELECT setval('segment_span_id_seq', 100);
"""


def test_T1_check_summary_on_the_sample(core_engine: Engine) -> None:
    run(core_engine, SAMPLE)
    assert summary(core_engine) == {
        "pages_without_span": 1, "missing_segment_status": 33, "status_without_span": 0,
        "span_contradicts_status": 0, "span_outside_book": 0, "broken_chain": 0, "x99_not_empty": 0,
        "counts_reconcile": 1, "seized_items_untallied": 0, "identifier_conflicts_open": 0}
    # T1b
    assert q(core_engine, "SELECT book_id, file_page FROM check_pages_without_span") == [(1, 10)]
    # T1c
    assert q(core_engine, """SELECT book_id, pages_in_book, page_rows, pages_covered, pages_in_x99,
                                    pages_in_two_spans, span_count FROM v_coverage_reconciliation""") == [(1, 10, 10, 9, 0, 1, 5)]
    # T1d
    assert q(core_engine, "SELECT label, count(*) FROM check_missing_segment_status GROUP BY label") == [("CS 33/03", 33)]


def test_T2_page_10_in_x99_raises_the_warning(core_engine: Engine) -> None:
    run(core_engine, "INSERT INTO segment_span (id, book_id, code, start_page, end_page) VALUES (50, 1, 'X99', 10, 10)")
    assert q(core_engine, "SELECT book_id, file_page FROM check_x99_not_empty") == [(1, 10)]
    assert q(core_engine, "SELECT book_id, file_name, pages_in_book, page_rows, pages_covered, pages_in_x99 FROM check_counts_reconcile") == [
        (1, "1.pdf", 10, 10, 10, 1)]


def test_T3_reclassify_to_x03_clears_the_checks(core_engine: Engine) -> None:
    run(core_engine, "UPDATE segment_span SET code = 'X03' WHERE id = 50")
    s = summary(core_engine)
    assert (s["pages_without_span"], s["x99_not_empty"], s["counts_reconcile"]) == (0, 0, 0)


def test_T5_four_deliberate_faults_each_caught_by_the_right_view(core_engine: Engine) -> None:
    with core_engine.connect() as c:
        tx = c.begin()
        run_script(c, """
          UPDATE segment_status SET status = 'PRESENT' WHERE charge_sheet_id = 1 AND code = 'M11';   -- PRESENT, no span
          INSERT INTO segment_span (charge_sheet_id, book_id, code, start_page, end_page) VALUES
            (1, 1, 'M09', 3, 3), (1, 1, 'M15', 7, 7);                                            -- MISSING with a span (x2)
          INSERT INTO segment_span (charge_sheet_id, book_id, code, start_page, end_page) VALUES (1, 1, 'M14', 9, 12); -- past the end
          UPDATE charge_sheet SET report_date = '2002-01-01' WHERE id = 2;                       -- supplement before original
        """)
        got = dict(c.execute(text("SELECT chk, rows_found FROM check_summary")).all())
        tx.rollback()
    assert got["missing_segment_status"] == 33
    assert got["status_without_span"] == 1
    assert got["span_contradicts_status"] == 2
    assert got["span_outside_book"] == 1
    assert got["broken_chain"] == 1
    after = {k: v for k, v in summary(core_engine).items() if v}
    assert after == {"missing_segment_status": 33}


# --------------------------------------------------------------------------- tally (chapter 17.4)
TALLY_BUNDLE = """
INSERT INTO seizure (id, case_id, memo_no, memo_date) VALUES (1, 1, 'PN-1', '2002-09-13');
INSERT INTO seized_item (id, seizure_id, item_no_as_written, description, item_kind, copy_kind) VALUES
 (1, 1, '1', 'Cheque no. 984100', 'M33C', 'unknown'),
 (2, 1, '2', 'Nine contract notes', 'M33D', 'unknown'),
 (3, 1, '3', 'Board resolution no. 4', 'M33G', 'unknown'),
 (4, 1, '4', 'One CD, label "ALIP-A"', 'M33A', 'unknown');
INSERT INTO doc_identifier (seized_item_id, id_kind, value_as_written, value_norm) VALUES (1, 'cheque', 'No. 984100', '984100');
INSERT INTO handover_event (id, case_id, mode, book_id) VALUES (1, 1, 'in_chargesheet_bundle', 1);
INSERT INTO handover_item (id, event_id, item_kind, copy_kind, description, pages) VALUES
 (1, 1, 'M33C', 'xerox', 'Cheque 984100', 'file p. 7'),
 (2, 1, 'M33D', 'xerox', 'Four contract notes', 'file pp. 8-9'),
 (3, 1, 'M33I', 'xerox', 'Letter dated 16/04/2002 from the bank', 'file p. 9');
INSERT INTO doc_identifier (handover_item_id, id_kind, value_as_written, value_norm) VALUES (1, 'cheque', '984100', '984100');
INSERT INTO tally (id, seized_item_id, handover_item_id, status, pass_no) VALUES (1, 1, 1, 'MATCHED', 1);
INSERT INTO tally (id, seized_item_id, handover_item_id, status, pass_no, missing_pages) VALUES (2, 2, 2, 'PARTIAL', 2, '5 of 9 contract notes');
INSERT INTO tally (id, seized_item_id, status) VALUES (3, 3, 'NOT_SUPPLIED'), (4, 4, 'NOT_SUPPLIED');
INSERT INTO tally (id, handover_item_id, status) VALUES (5, 3, 'UNLISTED');
INSERT INTO tally_reference (tally_id, handover_item_id) VALUES (1, 1), (2, 2);
SELECT setval('tally_id_seq', 100), setval('seized_item_id_seq', 100), setval('handover_item_id_seq', 100),
       setval('seizure_id_seq', 100), setval('handover_event_id_seq', 100);
"""

REGISTER = """SELECT item_no, item_kind, supply_position, where_found, references_shown, missing_pages
              FROM v_seizure_supply_register ORDER BY item_no"""


def test_T4_seizure_list_against_the_bundle_only(core_engine: Engine) -> None:
    run(core_engine, TALLY_BUNDLE)
    assert q(core_engine, REGISTER) == [
        ("1", "M33C", "SUPPLIED", "IN CHARGE SHEET BUNDLE", "Charge sheet bundle, file p. 7 [xerox]", None),
        ("2", "M33D", "PARTLY SUPPLIED", "IN CHARGE SHEET BUNDLE", "Charge sheet bundle, file pp. 8-9 [xerox]", "5 of 9 contract notes"),
        ("3", "M33G", "NOT SUPPLIED", "NOT FOUND YET", None, None),
        ("4", "M33A", "NOT SUPPLIED", "NOT FOUND YET", None, None)]
    # T4b
    assert q(core_engine, "SELECT seized_item_id, memo_no, item_no_as_written, status FROM v_retally_queue ORDER BY 1") == [
        (2, "PN-1", "2", "PARTIAL"), (3, "PN-1", "3", "NOT_SUPPLIED"), (4, "PN-1", "4", "NOT_SUPPLIED")]
    # T4c
    assert q(core_engine, "SELECT id, item_kind, description, pages FROM v_supplied_not_listed") == [
        (3, "M33I", "Letter dated 16/04/2002 from the bank", "file p. 9")]


SUPPLEMENTARY = """
INSERT INTO book (id, case_id, kind, file_name, sha256, page_count, received_on, for_charge_sheet_id)
  VALUES (2, 1, 'supplementary', 'supp-1.pdf', 'hash-book-2', 6, '2003-05-02', 1);
INSERT INTO page (book_id, file_page) SELECT 2, g FROM generate_series(1, 6) g;
INSERT INTO segment_span (book_id, code, start_page, end_page) VALUES (2, 'M33C', 1, 1), (2, 'M33G', 2, 3), (2, 'M33D', 4, 6);
INSERT INTO handover_event (id, case_id, mode, book_id, handed_on) VALUES (2, 1, 'paper', 2, '2003-05-02');
INSERT INTO handover_item (id, event_id, item_kind, copy_kind, description, pages) VALUES
 (11, 2, 'M33C', 'original', 'Cheque 984100', 'supplementary p. 1'),
 (12, 2, 'M33G', 'original', 'Board resolution no. 4', 'supplementary pp. 2-3'),
 (13, 2, 'M33D', 'original', 'Five contract notes', 'supplementary pp. 4-6');
-- second reference for item 1 (cheque): found again, now as the original
INSERT INTO tally_reference (tally_id, handover_item_id) VALUES (1, 11);
-- item 3 (resolution) was NOT_SUPPLIED, now found only in the supplementary
UPDATE tally SET status = 'MATCHED', handover_item_id = 12, pass_no = 2 WHERE id = 3;
INSERT INTO tally_reference (tally_id, handover_item_id) VALUES (3, 12);
-- item 2 (contract notes): five more sheets arrive, a person confirms the set is complete
UPDATE tally SET status = 'MATCHED', missing_pages = NULL, confirmed_by = 'advocate' WHERE id = 2;
INSERT INTO tally_reference (tally_id, handover_item_id) VALUES (2, 13);
SELECT setval('book_id_seq', 100);   -- the fixtures use fixed ids; move the sequence past them
"""


def test_T6_supplementary_book_and_the_two_place_tally(core_engine: Engine) -> None:
    run(core_engine, SUPPLEMENTARY)
    got = q(core_engine, "SELECT item_no, item_kind, supply_position, where_found, references_shown FROM v_seizure_supply_register ORDER BY item_no")
    assert got == [
        ("1", "M33C", "SUPPLIED", "IN BOTH PLACES",
         "Charge sheet bundle, file p. 7 [xerox]; Supplementary (received 2003-05-02), supplementary p. 1 [original]"),
        ("2", "M33D", "SUPPLIED", "IN BOTH PLACES",
         "Charge sheet bundle, file pp. 8-9 [xerox]; Supplementary (received 2003-05-02), supplementary pp. 4-6 [original]"),
        ("3", "M33G", "SUPPLIED", "IN SUPPLEMENTARY", "Supplementary (received 2003-05-02), supplementary pp. 2-3 [original]"),
        ("4", "M33A", "NOT SUPPLIED", "NOT FOUND YET", None)]
    # T6b
    assert q(core_engine, "SELECT item_no, supply_position, where_found FROM v_not_supplied") == [("4", "NOT SUPPLIED", "NOT FOUND YET")]
    # T6c
    assert q(core_engine, "SELECT seized_item_id, item_no_as_written, status FROM v_retally_queue") == [(4, "4", "NOT_SUPPLIED")]
    # T6d: found twice, still one row
    assert q(core_engine, "SELECT (SELECT count(*) FROM seized_item), (SELECT count(*) FROM tally WHERE seized_item_id IS NOT NULL)") == [(4, 4)]
    # the six pages of the supplementary book are all in M33 spans (chapter 15.2, last paragraph)
    assert q(core_engine, "SELECT pages_in_book, pages_covered, span_count FROM v_coverage_reconciliation WHERE book_id = 2") == [(6, 6, 3)]
    # T6e
    with pytest.raises(psycopg.Error, match="one_tally_per_seized_item"):
        run(core_engine, "INSERT INTO tally (seized_item_id, status) VALUES (1, 'NOT_SUPPLIED')")


CONFLICTS = """
INSERT INTO seizure (id, case_id, memo_no, memo_date) VALUES (2, 1, 'PN-13', '2002-10-01');
INSERT INTO seized_item (id, seizure_id, item_no_as_written, description, item_kind, copy_kind) VALUES
 (5, 1, '5', 'Cheque 550703', 'M33C', 'original'),
 (6, 2, '2', 'Cheque 550703 (copy)', 'M33C', 'xerox'),
 (7, 2, '3', 'Cheque 13649', 'M33C', 'original'),
 (8, 2, '4', 'Cheque 13649', 'M33C', 'original'),
 (9, 2, '5', 'Cheque 016105', 'M33C', 'unknown'),
 (10, 2, '6', 'Cheque 16105', 'M33C', 'unknown');
INSERT INTO doc_identifier (seized_item_id, id_kind, value_as_written, value_norm) VALUES
 (5, 'cheque', '550703', '550703'), (6, 'cheque', '550703', '550703'),
 (7, 'cheque', '13649', '13649'), (8, 'cheque', '13649', '13649'),
 (9, 'cheque', '016105', '16105'), (10, 'cheque', '16105', '16105');
INSERT INTO tally (seized_item_id, status) SELECT g, 'NOT_SUPPLIED' FROM generate_series(5, 10) g;
"""


def test_T7_identifier_conflicts_graded_and_decided(core_engine: Engine) -> None:
    run(core_engine, CONFLICTS)
    assert q(core_engine, "SELECT id_kind, value_norm, articles, severity FROM check_identifier_conflicts_open c JOIN v_identifier_conflict v USING (id_kind, value_norm, severity) ORDER BY value_norm") == [
        ("cheque", "13649", 2, "HIGH (two originals or two xerox)"),
        ("cheque", "16105", 2, "REVIEW (copy kind not known)"),
        ("cheque", "550703", 2, "LOW (original + xerox)")]
    where = dict(q(core_engine, "SELECT value_norm, where_it_appears FROM v_identifier_conflict"))
    assert "Memo PN-1 item 5 [original] page not recorded" in where["550703"]
    assert "Memo PN-13 item 2 [xerox] page not recorded" in where["550703"]
    # T7b: a person decides 550703; it leaves the open list, the other two stay
    run(core_engine, "INSERT INTO conflict_decision (id_kind, value_norm, decision, decided_by) VALUES ('cheque', '550703', 'same_item', 'advocate')")
    assert q(core_engine, "SELECT value_norm FROM check_identifier_conflicts_open ORDER BY 1") == [("13649",), ("16105",)]
    # T7c
    assert summary(core_engine) == {
        "pages_without_span": 0, "missing_segment_status": 33, "status_without_span": 0,
        "span_contradicts_status": 0, "span_outside_book": 0, "broken_chain": 0, "x99_not_empty": 0,
        "counts_reconcile": 0, "seized_items_untallied": 0, "identifier_conflicts_open": 2}


# --------------------------------------------------------------------------- E1 to E18
BAD_INSERTS = [
    ("E1 status MISFILED without naming the other report", "segment_status_check",
     "INSERT INTO segment_status (charge_sheet_id, code, status) VALUES (2, 'M23', 'MISFILED')"),
    ("E2 supplementary report with no supplements_id", "charge_sheet_check",
     "INSERT INTO charge_sheet (fir_id, label, report_type) VALUES (1, 'CS bad-2', 'supplementary')"),
    ("E3 span ends before it starts", "segment_span_check",
     "INSERT INTO segment_span (charge_sheet_id, book_id, code, start_page, end_page) VALUES (1, 1, 'M14', 5, 3)"),
    ("E4 M-code span with no report", "m_needs_report",
     "INSERT INTO segment_span (book_id, code, start_page, end_page) VALUES (1, 'M14', 1, 1)"),
    ("E5 status value outside the nine", "segment_status_status_fkey",
     "INSERT INTO segment_status (charge_sheet_id, code, status) VALUES (2, 'M01', 'VERIFIED')"),
    ("E6 digit disagreement without an issue", "ocr_disagreement_check",
     "INSERT INTO ocr_disagreement (page_id, reading_1, reading_2, is_digit) VALUES (1, '984100', '984106', true)"),
    ("E7 a report that supplements itself", "charge_sheet_check1",
     "UPDATE charge_sheet SET supplements_id = id WHERE id = 2"),
    ("E8 identifier tagged to both sides", "doc_identifier_check",
     "INSERT INTO doc_identifier (seized_item_id, handover_item_id, id_kind, value_as_written, value_norm) VALUES (1, 1, 'cheque', '1', '1')"),
    ("E9 same file uploaded twice (same hash)", "book_case_id_sha256_key",
     "INSERT INTO book (case_id, kind, file_name, sha256, page_count) VALUES (1, 'chargesheet', 'again.pdf', 'hash-book-1', 10)"),
    ("E10 NOT_SUPPLIED line that names a supplied item", "tally_check",
     "INSERT INTO tally (seized_item_id, handover_item_id, status) VALUES (NULL, 1, 'NOT_SUPPLIED')"),
    ("E11 semantic (pass 4) match marked MATCHED with no person", "tally_check3",
     "UPDATE tally SET status = 'MATCHED', handover_item_id = 1, pass_no = 4, confirmed_by = NULL WHERE seized_item_id = 4"),
    ("E12 PARTIAL with no missing pages recorded", "tally_check4",
     "UPDATE tally SET status = 'PARTIAL', handover_item_id = 1, pass_no = 2, missing_pages = NULL WHERE seized_item_id = 4"),
    ("E13 seized item given a non-M33 kind", "seized_item_item_kind_check",
     "INSERT INTO seized_item (seizure_id, item_no_as_written, description, item_kind) VALUES (1, '99', 'x', 'M01')"),
    ("E14 supplementary book with no date and no report named", "book_check",
     "INSERT INTO book (case_id, kind, file_name, sha256, page_count) VALUES (1, 'supplementary', 's.pdf', 'hash-x', 3)"),
    ("E15 second tally line for an item that already has one", "one_tally_per_seized_item",
     "INSERT INTO tally (seized_item_id, status) VALUES (3, 'NOT_SUPPLIED')"),
    ("E16 old handover code H03 used as an item kind", "handover_item_item_kind",
     "INSERT INTO handover_item (event_id, item_kind, description) VALUES (1, 'H03', 'cheque')"),
    ("E17 conflict decision outside the four allowed", "conflict_decision_decision_check",
     "INSERT INTO conflict_decision (id_kind, value_norm, decision, decided_by) VALUES ('cheque', '13649', 'merge', 'x')"),
    ("E18 the retired DUPLICATE tally status", "tally_status_check",
     "INSERT INTO tally (seized_item_id, handover_item_id, status) VALUES (4, 1, 'DUPLICATE')"),
]


@pytest.mark.parametrize(("label", "constraint", "sql"), BAD_INSERTS, ids=[b[0].split()[0] for b in BAD_INSERTS])
def test_E_bad_insert_is_refused_by_the_intended_rule(core_engine: Engine, label: str, constraint: str, sql: str) -> None:
    with pytest.raises(psycopg.Error) as err:
        run(core_engine, sql)
    assert constraint in str(err.value), f"{label}: refused, but not by {constraint}: {err.value}"
