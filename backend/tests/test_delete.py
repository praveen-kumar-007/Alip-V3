"""Deleting a PDF and deleting a case (user's request of 30 November 2026): everything that came from the file
goes with it, nothing is left behind, the rest of the case stays right, and the audit log keeps the record.
SYNTHETIC papers only."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from app.config import get_settings
from app.core import storage
from app.core.security import User
from app.db.session import one, rows, scalar, unit_of_work
from app.pipeline import runner
from app.services import books, purge
from tests import synth
from tests.test_pipeline_e2e import REVIEWER, case, confirm_all, upload  # noqa: F401  (case is a fixture)

ADMIN = User(1, "reviewer1", "Test Reviewer", "administrator")
# tables that hold case data. Reference tables, users, sessions and the audit log are not case data.
KEEP = {"segment_code", "thing_kind", "status_value", "issue_kind_policy", "statute_section", "statute_not_found", "app_user", "app_session", "audit_log"}


def case_data_rows() -> dict[str, int]:
    with unit_of_work("t") as c:
        tables = [r["table_name"] for r in rows(c, "SELECT table_name FROM information_schema.tables WHERE table_schema = 'alip' AND table_type = 'BASE TABLE'")]
        return {t: n for t in tables if t not in KEEP and (n := scalar(c, f"SELECT count(*) FROM {t}"))}


def build(case_id: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """A charge-sheet book taken through both phases, and a supplementary book tallied against it."""
    book = upload(case_id, synth.BUNDLE_PAGES)
    runner.run_pending()
    confirm_all(case_id, book["id"])
    with unit_of_work("reviewer1") as c:
        from app.services import review

        x = one(c, "SELECT id FROM segment_span WHERE book_id = :b AND code = 'X99'", {"b": book["id"]})
        review.reject_span(c, REVIEWER, case_id, x["id"], "coded by hand")
        review.create_span(c, REVIEWER, case_id, book_id=book["id"], code="M33", start_page=9, end_page=9)
        books.continue_book(c, REVIEWER, one(c, "SELECT * FROM book WHERE id = :b", {"b": book["id"]}))
        cs = one(c, "SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b", {"b": book["id"]})["charge_sheet_id"]
    runner.run_pending()
    supp = upload(case_id, synth.SUPPLEMENTARY_PAGES, kind="supplementary", received_on=date(2003, 5, 2), for_charge_sheet_id=cs)
    runner.run_pending()
    confirm_all(case_id, supp["id"])
    with unit_of_work("reviewer1") as c:
        books.continue_book(c, REVIEWER, one(c, "SELECT * FROM book WHERE id = :b", {"b": supp["id"]}))
    runner.run_pending()
    return book, supp


def register(case_id: int) -> dict[str, tuple[str, str]]:
    with unit_of_work("t") as c:
        return {r["item_no"]: (r["supply_position"], r["where_found"]) for r in rows(c, "SELECT * FROM v_register_detail WHERE case_id = :c", {"c": case_id})}


def test_deleting_a_pdf_removes_everything_from_it_and_leaves_the_rest_right(case: dict[str, Any]) -> None:  # noqa: F811
    cid = case["id"]
    book, supp = build(cid)
    assert register(cid)["1"] == ("SUPPLIED", "IN BOTH PLACES") and register(cid)["3"] == ("SUPPLIED", "IN SUPPLEMENTARY")
    with unit_of_work("t") as c:
        book_row = one(c, "SELECT * FROM book WHERE id = :b", {"b": book["id"]})
        supp_row = one(c, "SELECT * FROM book WHERE id = :b", {"b": supp["id"]})
    supp_pdf = storage.original_path(cid, supp_row["sha256"])
    assert supp_pdf.exists()
    kept = get_settings().data_dir / "kept_originals_synthetic" / f"03_{supp_row['sha256']}.pdf"      # a copy an operator kept aside
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_bytes(supp_pdf.read_bytes())

    # the name must be typed; the charge sheet cannot go while a supplementary upload is filed for its report
    with unit_of_work("a") as c, pytest.raises(books.Refused, match="type its name"):
        purge.delete_book(c, ADMIN, supp_row, "wrong name")
    with unit_of_work("a") as c, pytest.raises(books.Refused, match="Delete those supplementary uploads first"):
        purge.delete_book(c, ADMIN, book_row, book_row["file_name"])
    assert register(cid)["1"] == ("SUPPLIED", "IN BOTH PLACES")                              # a refusal changes nothing

    # ---- delete the supplementary PDF
    with unit_of_work("a") as c:
        out = purge.delete_book(c, ADMIN, supp_row, supp_row["file_name"])
    assert out["rows_removed"]["pages"] == 3 and out["rows_removed"]["supplied items"] == 3
    runner.run_pending()                                                                     # the tally of the case runs again
    with unit_of_work("t") as c:
        for table, col in (("page", "book_id"), ("segment_span", "book_id"), ("handover_item", "book_id"), ("chunk", "book_id"),
                           ("handover_event", "book_id"), ("job", "book_id"), ("issue", "book_id")):
            assert scalar(c, f"SELECT count(*) FROM {table} WHERE {col} = :b", {"b": supp["id"]}) == 0, table
        assert scalar(c, "SELECT count(*) FROM book WHERE id = :b", {"b": supp["id"]}) == 0
        # every column of every table that names a file (the database's own list of links): none names the deleted file
        for ref in rows(c, """SELECT c.conrelid::regclass::text AS tbl, a.attname AS col FROM pg_constraint c
                                JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
                                WHERE c.contype = 'f' AND c.confrelid = 'alip.book'::regclass"""):
            assert scalar(c, f'SELECT count(*) FROM {ref["tbl"]} WHERE "{ref["col"]}" = :b', {"b": supp["id"]}) == 0, ref
        assert scalar(c, "SELECT count(*) FROM tally_reference tr WHERE NOT EXISTS (SELECT 1 FROM handover_item h WHERE h.id = tr.handover_item_id)") == 0
        assert scalar(c, "SELECT count(*) FROM v_supplied_not_listed") == 0                   # the letter went with its file
        assert scalar(c, "SELECT count(*) FROM v_identifier_conflict_supplied") == 0
    assert not supp_pdf.exists() and not kept.exists()
    # the rest of the case is right again: the cheque is found in the bundle only; the resolution is not found any more
    assert register(cid) == {"1": ("SUPPLIED", "IN CHARGE SHEET BUNDLE"), "2": ("NOT SUPPLIED", "NOT FOUND YET"),
                             "3": ("NOT SUPPLIED", "NOT FOUND YET"), "4": ("NOT SUPPLIED", "NOT FOUND YET")}
    # the same file can be uploaded again afterwards (no stale "already uploaded")
    again = upload(cid, synth.SUPPLEMENTARY_PAGES, kind="supplementary", received_on=date(2003, 6, 1),
                   for_charge_sheet_id=scalar_one("SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b", b=book["id"]))
    runner.run_pending()
    with unit_of_work("a") as c:
        purge.delete_book(c, ADMIN, one(c, "SELECT * FROM book WHERE id = :b", {"b": again["id"]}), "synthetic.pdf")
    runner.run_pending()

    # ---- now the charge sheet itself
    with unit_of_work("a") as c:
        out = purge.delete_book(c, ADMIN, book_row, book_row["file_name"])
    assert out["rows_removed"]["pages"] == 12 and out["rows_removed"]["seized items"] == 4 and out["rows_removed"]["reports"] == 1
    left = case_data_rows()
    assert set(left) <= {"court_case", "case_member"}, left                                   # the empty case and its member remain; nothing else
    assert not storage.original_path(cid, book_row["sha256"]).exists()
    with unit_of_work("t") as c:
        log = rows(c, "SELECT action, before, after FROM audit_log WHERE action = 'book.delete' ORDER BY id")
        assert len(log) == 3 and log[-1]["before"]["sha256"] == book_row["sha256"] and log[-1]["after"]["rows_removed"]["pages"] == 12
        assert scalar(c, "SELECT count(*) FROM check_audit_chain_broken") == 0


def test_deleting_a_case_leaves_nothing_but_the_audit_record(case: dict[str, Any]) -> None:  # noqa: F811
    cid = case["id"]
    book, supp = build(cid)
    with unit_of_work("a") as c:                                                              # a second case must not be touched
        other = books.create_case(c, REVIEWER, "SYNTHETIC-OTHER", None, None)
    other_book = upload(other["id"], synth.SUPPLEMENTARY_PAGES)
    runner.run_pending()
    before_other = scalar_one("SELECT count(*) FROM page WHERE book_id = :b", b=other_book["id"])
    with unit_of_work("a") as c:
        # a line of the first file's index found in the second file (5 December 2026: the case delete stopped on this)
        c.exec_driver_sql("UPDATE alip.document_index_item SET found_result = 'PROBABLE', found_book_id = %s, found_page = 1 WHERE book_id = %s",
                          (supp["id"], book["id"]))
        row = one(c, "SELECT * FROM court_case WHERE id = :c", {"c": cid})
        with pytest.raises(books.Refused, match="type its label"):
            purge.delete_case(c, ADMIN, row, "something else")
        out = purge.delete_case(c, ADMIN, row, row["label"])
    assert out["files_deleted"] == 2
    with unit_of_work("t") as c:
        assert scalar(c, "SELECT count(*) FROM court_case WHERE id = :c", {"c": cid}) == 0
        for table in ("book", "seizure", "handover_event", "person", "job", "issue", "llm_call", "chunk", "conflict_decision", "case_member"):
            assert scalar(c, f"SELECT count(*) FROM {table} WHERE case_id = :c", {"c": cid}) == 0, table
        assert scalar(c, "SELECT count(*) FROM fir WHERE case_id = :c", {"c": cid}) == 0
        assert scalar(c, "SELECT count(*) FROM page WHERE book_id IN (:a, :b)", {"a": book["id"], "b": supp["id"]}) == 0
        assert scalar(c, "SELECT count(*) FROM tally") == 0 and scalar(c, "SELECT count(*) FROM seized_item") == 0
        # the other case is exactly as it was
        assert scalar(c, "SELECT count(*) FROM page WHERE book_id = :b", {"b": other_book["id"]}) == before_other
        assert scalar(c, "SELECT count(*) FROM court_case") == 1
        deleted = one(c, "SELECT before, after FROM audit_log WHERE action = 'case.delete'")
        assert deleted["before"]["label"] == "SYNTHETIC-CASE-1" and len(deleted["before"]["files"]) == 2
        assert scalar(c, "SELECT count(*) FROM check_audit_chain_broken") == 0
    assert not (storage.original_path(cid, book["sha256"])).exists()
    # only the other case's rows remain in the case-data tables
    left = case_data_rows()
    with unit_of_work("t") as c:
        assert left["court_case"] == 1 and left["book"] == 1 and scalar(c, "SELECT case_id FROM book") == other["id"]


def scalar_one(sql: str, **p: Any) -> Any:
    with unit_of_work("t") as c:
        return scalar(c, sql, p)
