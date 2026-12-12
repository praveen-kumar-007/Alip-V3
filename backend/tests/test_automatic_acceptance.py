"""Automatic acceptance (decision D-31, the user's instruction of 2 December 2026): what the machine read and nothing
speaks against is accepted without a person; only a conflict or a mismatch waits for a person, with its reason; a
person's confirmation still means a person. SYNTHETIC papers only."""

from __future__ import annotations

from datetime import date
from typing import Any

from app.db.session import one, rows, scalar, unit_of_work
from app.pipeline import runner, s12_checks, s12b_doubts
from app.services import books, review
from tests import synth
from tests.test_pipeline_e2e import REVIEWER, case, upload  # noqa: F401  (case is a fixture)


def states(book_id: int) -> dict[int, dict[str, Any]]:
    with unit_of_work("t") as c:
        return {r["span_id"]: r for r in rows(c, "SELECT * FROM v_span_review WHERE book_id = :b", {"b": book_id})}


def test_a_label_nothing_speaks_against_is_accepted_and_a_mismatch_waits_for_a_person(case: dict[str, Any]) -> None:  # noqa: F811
    case_id = case["id"]
    book = upload(case_id, synth.BUNDLE_PAGES)
    runner.run_pending()                                                          # both phases, the doubts stage among them
    before = states(book["id"])
    assert before and all(s["review_state"] in ("auto", "needs_person") for s in before.values())     # nobody confirmed anything
    waiting = {s["code"]: s["review_reasons"] for s in before.values() if s["review_state"] == "needs_person"}
    # What waits, and why: the unclassified page; and the forwarding report's span, which runs over the index page that
    # carries its own label (two labels of different parts on file p. 2). Every label that waits says its reason.
    assert set(waiting) == {"X99", "M01", "M09"} and all(waiting.values()), waiting
    assert any("two labels of different parts" in r for r in waiting["M09"] + waiting["M01"])
    assert len([s for s in before.values() if s["review_state"] == "auto"]) >= 5
    with unit_of_work("t") as c:
        # a finding about the papers themselves is for the lawyer and waits for nobody, whatever its severity
        assert scalar(c, "SELECT count(*) FROM issue WHERE status = 'open' AND kind = 'offset_change' AND severity = 'high'") >= 1
        assert scalar(c, "SELECT count(*) FROM v_issue_needing_person WHERE kind IN ('offset_change', 'near_duplicate', 'printed_page_not_found')") == 0
        cs = one(c, "SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b", {"b": book["id"]})["charge_sheet_id"]

    # ---- a wrong label: pages 3-4 (the final report and the brief facts) called "witness statements"
    with unit_of_work("reviewer1") as c:
        bad = review.create_span(c, REVIEWER, case_id, book_id=book["id"], code="M14", start_page=3, end_page=4, charge_sheet_id=cs, confirm=False)
        found = s12b_doubts.run(c, book["id"]).stats
    assert found["label_words_missing"] == 1 and found["labels_overlap"] >= 1
    st = states(book["id"])[bad["id"]]
    assert st["review_state"] == "needs_person" and any("none of the words such a paper normally carries" in r for r in st["review_reasons"])
    with unit_of_work("t") as c:
        cov = s12_checks.book_coverage(c, book["id"])
        assert cov["spans_needing_person"] >= 2 and any("need a person" in r for r in cov["not_finished_because"])
        assert {3, 4} <= set(s12_checks.uncovered_pages(c, book["id"])["needs_person"])

    # ---- the person looks and says the doubt is nothing: it is not asked again, and the label is accepted
    with unit_of_work("reviewer1") as c:
        for i in rows(c, "SELECT id FROM issue WHERE span_id = :s AND status = 'open'", {"s": bad["id"]}):
            review.resolve_issue(c, REVIEWER, case_id, i["id"], "resolved", "looked at the page")
        again = s12b_doubts.run(c, book["id"]).stats
    assert states(book["id"])[bad["id"]]["review_state"] == "auto"
    with unit_of_work("t") as c:
        assert scalar(c, "SELECT count(*) FROM issue WHERE span_id = :s AND status = 'open'", {"s": bad["id"]}) == 0
    assert again["doubts_found"] >= 1                                             # found again by the check, closed by the person's decision

    # ---- a person's confirmation is still a person's: the machine never writes its own name there
    with unit_of_work("reviewer1") as c:
        review.confirm_span(c, REVIEWER, case_id, bad["id"])
    assert states(book["id"])[bad["id"]]["review_state"] == "confirmed"
    with unit_of_work("t") as c:
        assert scalar(c, "SELECT count(*) FROM segment_span WHERE confirmed_by ~ '^(rule|llm|system|ml):'") == 0


def test_pieces_of_one_report_taken_for_three_reports_are_merged_into_one(case: dict[str, Any]) -> None:  # noqa: F811
    """Seen on the first real case (5 December 2026): the index, the form and the property list of ONE charge sheet were
    each made a report, and the upload screen offered three reports. Everything that hangs on the pieces moves to the one
    kept; nothing read from the papers is lost."""
    from app.services.books import Refused

    case_id = case["id"]
    book = upload(case_id, synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("reviewer1") as c:
        keep = one(c, "SELECT charge_sheet_id AS id FROM charge_sheet_extent WHERE book_id = :b", {"b": book["id"]})["id"]
        first = one(c, "SELECT start_page, end_page FROM charge_sheet_extent WHERE charge_sheet_id = :k", {"k": keep})
        # two more "reports" cut out of the same charge sheet, as the boundary rule did: one of them under another FIR
        c.exec_driver_sql("UPDATE alip.charge_sheet_extent SET end_page = 6 WHERE charge_sheet_id = %s", (keep,))
        two = review.add_report(c, REVIEWER, case_id, book_id=book["id"], start_page=7, end_page=9, label="Report at book 1 p. 7", fir_no="[not stated]",
                                report_type="original", report_no=None, report_date=None, supplements_id=None)
        three = review.add_report(c, REVIEWER, case_id, book_id=book["id"], start_page=10, end_page=12, label="Report at book 1 p. 10", fir_no="[not stated]",
                                  report_type="original", report_no=None, report_date=None, supplements_id=None)
        c.exec_driver_sql("UPDATE alip.segment_span SET charge_sheet_id = %s WHERE book_id = %s AND charge_sheet_id IS NOT NULL AND start_page BETWEEN 7 AND 9", (two["id"], book["id"]))
        c.exec_driver_sql("UPDATE alip.charge_sheet_seizure SET charge_sheet_id = %s", (two["id"],))
        c.exec_driver_sql("UPDATE alip.statement SET charge_sheet_id = %s", (two["id"],))
        c.exec_driver_sql("UPDATE alip.fact_source SET entity_id = %s WHERE entity = 'charge_sheet' AND field = 'ps_name'", (three["id"],))
        values_before = scalar(c, "SELECT (SELECT count(*) FROM statement) + (SELECT count(*) FROM seized_item) + (SELECT count(*) FROM fact_source) + (SELECT count(*) FROM segment_span)")
        with_reports = scalar(c, "SELECT count(*) FROM charge_sheet")
        assert with_reports == 3
        out = review.merge_reports(c, REVIEWER, case_id, keep, [two["id"], three["id"]])
    with unit_of_work("t") as c:
        assert rows(c, "SELECT id FROM charge_sheet") == [{"id": keep}]                                # one report, the one kept
        assert rows(c, "SELECT book_id, start_page, end_page, confirmed_by FROM charge_sheet_extent") == [
            {"book_id": book["id"], "start_page": first["start_page"], "end_page": 12, "confirmed_by": "reviewer1"}]
        # nothing read from the papers was lost, and nothing points at a report that is gone
        assert scalar(c, "SELECT (SELECT count(*) FROM statement) + (SELECT count(*) FROM seized_item) + (SELECT count(*) FROM fact_source) + (SELECT count(*) FROM segment_span)") == values_before
        assert scalar(c, "SELECT count(*) FROM statement WHERE charge_sheet_id <> :k", {"k": keep}) == 0
        assert scalar(c, "SELECT count(*) FROM segment_span WHERE charge_sheet_id IS NOT NULL AND charge_sheet_id <> :k", {"k": keep}) == 0
        assert scalar(c, "SELECT count(*) FROM charge_sheet_seizure WHERE charge_sheet_id = :k", {"k": keep}) == 1
        assert scalar(c, "SELECT count(*) FROM fact_source WHERE entity = 'charge_sheet' AND entity_id <> :k", {"k": keep}) == 0
        assert scalar(c, "SELECT count(*) FROM segment_status WHERE charge_sheet_id <> :k", {"k": keep}) == 0 and out["statuses_suggested"] > 0
        assert scalar(c, "SELECT count(*) FROM audit_log WHERE action = 'report.merge'") == 1         # what the pieces were is kept in the log
    # a report of another case, or the report itself, cannot be "merged"
    with unit_of_work("reviewer1") as c:
        for wrong in ([keep], [99999]):
            try:
                review.merge_reports(c, REVIEWER, case_id, keep, wrong)
                raise AssertionError("a wrong merge was accepted")
            except Refused:
                pass


def test_a_file_with_nothing_against_it_is_finished_without_a_person_confirming_every_label(case: dict[str, Any]) -> None:  # noqa: F811
    case_id = case["id"]
    book = upload(case_id, synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("t") as c:
        cs = one(c, "SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b", {"b": book["id"]})["charge_sheet_id"]
    supp = upload(case_id, synth.SUPPLEMENTARY_PAGES, kind="supplementary", received_on=date(2003, 5, 2), for_charge_sheet_id=cs)
    runner.run_pending()
    st = states(supp["id"])
    assert len(st) == 3 and all(s["review_state"] == "auto" for s in st.values())  # three papers, none confirmed by anybody
    # One thing does wait for a person, and it is a real conflict: the two readers disagree about a figure of the cheque
    # number (the test's second reader misreads 984100). Nothing else holds the file back.
    with unit_of_work("t") as c:
        open_ = rows(c, "SELECT id, kind FROM v_issue_needing_person WHERE book_id = :b", {"b": supp["id"]})
    assert [i["kind"] for i in open_] == ["ocr_digit_disagreement"]
    with unit_of_work("reviewer1") as c:
        try:
            books.finish_book(c, REVIEWER, one(c, "SELECT * FROM book WHERE id = :b", {"b": supp["id"]}))
            raise AssertionError("the file was finished with a conflict open")
        except books.Refused as refused:
            assert "open issues that need a person 1" in str(refused) and "label needs a person 0" in str(refused)
    with unit_of_work("reviewer1") as c:
        review.resolve_issue(c, REVIEWER, case_id, open_[0]["id"], "resolved", "the page shows 984100")
        done = books.finish_book(c, REVIEWER, one(c, "SELECT * FROM book WHERE id = :b", {"b": supp["id"]}))
    assert done["state"] == "finished"
    with unit_of_work("t") as c:                                                  # and still nobody confirmed a single label of it
        assert scalar(c, "SELECT count(*) FROM segment_span WHERE book_id = :b AND confirmed_by IS NOT NULL", {"b": supp["id"]}) == 0
    # the charge sheet's own file still cannot be finished: one page is unclassified, and that does need a person
    with unit_of_work("reviewer1") as c:
        try:
            books.finish_book(c, REVIEWER, one(c, "SELECT * FROM book WHERE id = :b", {"b": book["id"]}))
            raise AssertionError("the file was finished with an unclassified page")
        except books.Refused as refused:
            assert "cannot be finished" in str(refused) and "label needs a person" in str(refused)
