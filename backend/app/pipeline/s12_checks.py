"""Stage 12: the zero-row checks (architecture 14.8 and chapter 15; prompts Step 12).

The checks themselves are VIEWS in the database (check_*). This module only reads them, scoped to one
case or one book, so the screens and the stage gates all ask the database the same question.
A book is finished only when every count that concerns it is zero; the database enforces that as well
(trigger book_finish_gate), so no code path can mark a book finished around the checks.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection

from app.db.session import one, rows, scalar

# name -> SQL returning the number of offending rows for one case. Each reads a check view of the schema.
CASE_CHECKS: dict[str, str] = {
    "pages_without_span": "SELECT count(*) FROM check_pages_without_span v JOIN book b ON b.id = v.book_id WHERE b.case_id = :c",
    "missing_segment_status": """SELECT count(*) FROM check_missing_segment_status v JOIN charge_sheet cs ON cs.id = v.charge_sheet_id
                                 JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = :c""",
    "status_without_span": """SELECT count(*) FROM check_status_without_span v JOIN charge_sheet cs ON cs.id = v.charge_sheet_id
                              JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = :c""",
    "span_contradicts_status": """SELECT count(*) FROM check_span_contradicts_status v JOIN charge_sheet cs ON cs.id = v.charge_sheet_id
                                  JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = :c""",
    "span_outside_book": "SELECT count(*) FROM check_span_outside_book v JOIN book b ON b.id = v.book_id WHERE b.case_id = :c",
    "broken_chain": "SELECT count(*) FROM check_broken_chain v JOIN charge_sheet cs ON cs.id = v.id JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = :c",
    "x99_not_empty": "SELECT count(*) FROM check_x99_not_empty v JOIN book b ON b.id = v.book_id WHERE b.case_id = :c",
    "counts_reconcile": "SELECT count(*) FROM check_counts_reconcile v JOIN book b ON b.id = v.book_id WHERE b.case_id = :c",
    "seized_items_untallied": """SELECT count(*) FROM check_seized_items_untallied v JOIN seized_item si ON si.id = v.id
                                 JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id = :c AND si.is_not_specified = false""",
    "identifier_conflicts_open": "SELECT count(*) FROM v_identifier_conflict_case WHERE case_id = :c AND decision_recorded IS NULL",
    # ---- checks added by v3 ----
    # D-31: a page waits for a person only when a check found something against its label
    "pages_needing_a_person": "SELECT count(*) FROM check_pages_needing_a_person v JOIN book b ON b.id = v.book_id WHERE b.case_id = :c",
    "fact_page_outside_span": """SELECT count(*) FROM check_fact_page_outside_span v JOIN segment_span s ON s.id = v.span_id
                                 JOIN book b ON b.id = s.book_id WHERE b.case_id = :c""",
    "identifier_conflicts_supplied_open": "SELECT count(*) FROM v_identifier_conflict_supplied WHERE case_id = :c AND decision_recorded IS NULL",
    "issues_needing_a_person": "SELECT count(*) FROM v_issue_needing_person WHERE case_id = :c",
}
CORE_CHECKS = ["pages_without_span", "missing_segment_status", "status_without_span", "span_contradicts_status", "span_outside_book",
               "broken_chain", "x99_not_empty", "counts_reconcile", "seized_items_untallied", "identifier_conflicts_open"]

EXPLAIN = {
    "pages_without_span": "Pages that no span covers",
    "missing_segment_status": "Report and required code with no status yet (a person must decide)",
    "status_without_span": "Status says PRESENT / PARTIAL / ERROR / LATE but there is no span",
    "span_contradicts_status": "Status says MISSING or NA but a span exists",
    "span_outside_book": "Spans that run past the last page of their book",
    "broken_chain": "Supplementary or further report with no earlier report, or dated before it",
    "x99_not_empty": "Pages whose only code is X99 (unclassified)",
    "counts_reconcile": "Books whose page counts do not balance",
    "seized_items_untallied": "Seized items with no tally line",
    "identifier_conflicts_open": "Same identifier on two or more seized articles, not yet decided",
    "pages_needing_a_person": "Pages whose label a check found something against (a person decides)",
    "fact_page_outside_span": "Extracted values whose page lies outside the span they cite",
    "identifier_conflicts_supplied_open": "Same identifier on two or more supplied articles, not yet decided",
    "issues_needing_a_person": "Open issues where the machine may be wrong: a conflict, a mismatch or a step that failed",
}


def case_summary(conn: Connection, case_id: int) -> list[dict[str, Any]]:
    out = []
    for name, sql in CASE_CHECKS.items():
        n = scalar(conn, sql, {"c": case_id})
        out.append({"check": name, "rows_found": int(n or 0), "core": name in CORE_CHECKS, "meaning": EXPLAIN[name]})
    return out


def book_coverage(conn: Connection, book_id: int) -> dict[str, Any]:
    """The reconciliation row of one book, with the gate result and the reasons it is not finished."""
    row = one(conn, """
        SELECT r.book_id, r.file_name, r.pages_in_book, r.page_rows, r.pages_covered, r.pages_in_x99, r.pages_in_two_spans,
               r.span_count, c.pages_confirmed, c.spans_unconfirmed, c.pages_needing_person, c.spans_needing_person,
               c.spans_accepted_automatically, b.state, b.kind, b.finished_at, b.finished_by,
               (SELECT count(*) FROM v_issue_needing_person i WHERE i.book_id = r.book_id) AS issues_needing_person
        FROM v_coverage_reconciliation r JOIN v_coverage_confirmed c ON c.book_id = r.book_id JOIN book b ON b.id = r.book_id
        WHERE r.book_id = :b""", {"b": book_id})
    if row is None:
        raise LookupError(f"book {book_id} does not exist")
    missing_status = one(conn, """SELECT count(*) AS n FROM check_missing_segment_status m
                                  WHERE m.charge_sheet_id IN (SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b)""", {"b": book_id})
    reports = one(conn, "SELECT count(DISTINCT charge_sheet_id) AS n FROM charge_sheet_extent WHERE book_id = :b", {"b": book_id})
    row["reports_in_book"] = reports["n"] if reports else 0
    row["status_rows_missing"] = missing_status["n"] if missing_status else 0
    reasons = []
    if row["page_rows"] != row["pages_in_book"]:
        reasons.append(f"{row['pages_in_book']} pages in the file but {row['page_rows']} page rows")
    if row["pages_covered"] != row["pages_in_book"]:
        reasons.append(f"{row['pages_in_book'] - row['pages_covered']} pages are in no span")
    if row["pages_in_x99"]:
        reasons.append(f"{row['pages_in_x99']} pages are still unclassified (X99)")
    # D-31: a label nothing speaks against is accepted automatically; only what a check found something against waits
    if row["spans_needing_person"]:
        reasons.append(f"{row['spans_needing_person']} labels need a person: a check found something against them")
    if row["issues_needing_person"]:
        reasons.append(f"{row['issues_needing_person']} open issues need a person (a conflict, a mismatch or a step that failed)")
    if row["status_rows_missing"]:
        reasons.append(f"{row['status_rows_missing']} status rows are still to be decided")
    row["balanced"] = not reasons
    row["not_finished_because"] = reasons
    return row


def uncovered_pages(conn: Connection, book_id: int) -> dict[str, list[int]]:
    return {
        "without_span": [r["file_page"] for r in rows(conn, "SELECT file_page FROM check_pages_without_span WHERE book_id = :b ORDER BY 1", {"b": book_id})],
        "x99": [r["file_page"] for r in rows(conn, "SELECT file_page FROM check_x99_not_empty WHERE book_id = :b ORDER BY 1", {"b": book_id})],
        "not_confirmed": [r["file_page"] for r in rows(conn, "SELECT file_page FROM check_pages_not_confirmed WHERE book_id = :b ORDER BY 1", {"b": book_id})],
        "needs_person": [r["file_page"] for r in rows(conn, "SELECT file_page FROM check_pages_needing_a_person WHERE book_id = :b ORDER BY 1", {"b": book_id})],
    }
