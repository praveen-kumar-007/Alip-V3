"""The rules added on 1 December 2026 after the first real files. All papers here are SYNTHETIC (tests/synth.py)."""

from __future__ import annotations

from typing import Any

import pytest

from app import llm
from app.db.session import one, rows, scalar, unit_of_work
from app.domain.text import paper_text, typist_notes
from app.pipeline import runner, s8b_llm
from tests import synth
from tests.test_pipeline_e2e import case, events, upload  # noqa: F401  (the fixture and the helpers of the main story)

NO_TITLE_PAGES = [
    "TYPED COPY\n[handwritten:] S. No 97 [handwritten sheet no.:] 267\nSYNTHETIC Bank Limited\nStatement of account of Alpha Synthetic\n"
    "Cheque No. 984100 for Rs. 5,59,419.44 dated 19/03/2002 was debited.",
    "TYPED COPY\n[handwritten sheet no.:] 268\nSYNTHETIC letter to the Manager, Sample Bank, dated 16/04/2002 about the account of Alpha Synthetic.",
]


def test_the_typists_banner_and_notes_are_not_the_papers_words() -> None:
    page = ("ENGLISH TRANSLATION — TYPED COPY\n[handwritten:] S. No 97 [handwritten sheet no.:] 267\n"
            "Office of the Dy. Supdt. of Police [Bank] Seizure Memo No. [7]\n[ K. B. Bele ]")
    assert paper_text(page).split("\n")[0].strip() == ""                       # the banner is gone
    assert "S. No 97" in paper_text(page) and "267" in paper_text(page)        # what was written by hand is on the paper
    assert "handwritten" not in paper_text(page)
    assert "[Bank]" in paper_text(page) and "[7]" in paper_text(page) and "[ K. B. Bele ]" in paper_text(page)   # the paper's own brackets stay
    assert typist_notes(page) == ["handwritten:", "handwritten sheet no.:"]


def test_a_file_with_no_title_page_is_still_put_under_a_report_and_read(case: dict[str, Any]) -> None:  # noqa: F811
    first = upload(case["id"], synth.BUNDLE_PAGES)
    runner.run_pending()
    second = upload(case["id"], NO_TITLE_PAGES)                                # a further volume: no charge-sheet title in it
    ran = runner.run_pending()
    assert [s for _, s in ran] == ["waiting_review", "done"]
    with unit_of_work("t") as c:
        cs_first = scalar(c, "SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b", {"b": first["id"]})
        ext = rows(c, "SELECT charge_sheet_id, start_page, end_page, suggested_by, confirmed_by FROM charge_sheet_extent WHERE book_id = :b", {"b": second["id"]})
        assert ext == [{"charge_sheet_id": cs_first, "start_page": 1, "end_page": 2, "suggested_by": "rule:continuation_volume", "confirmed_by": None}]
        assert scalar(c, "SELECT count(*) FROM issue WHERE kind = 'report_assumed_for_file' AND book_id = :b AND status = 'open'", {"b": second["id"]}) == 1
        assert scalar(c, "SELECT count(*) FROM issue WHERE kind = 'no_report_found'") == 0
        assert scalar(c, "SELECT count(*) FROM charge_sheet") == 1             # no second report was invented


def test_a_file_with_no_title_page_in_an_empty_case_gets_a_report_of_its_own(case: dict[str, Any]) -> None:  # noqa: F811
    book = upload(case["id"], NO_TITLE_PAGES)
    runner.run_pending()
    with unit_of_work("t") as c:
        got = one(c, """SELECT cs.report_type, cs.label, e.suggested_by, e.start_page, e.end_page FROM charge_sheet_extent e
                        JOIN charge_sheet cs ON cs.id = e.charge_sheet_id WHERE e.book_id = :b""", {"b": book["id"]})
    assert got is not None and (got["report_type"], got["suggested_by"], got["start_page"], got["end_page"]) == ("other", "rule:report_without_title", 1, 2)


def test_the_pieces_of_one_statement_become_one_row_with_what_was_said(case: dict[str, Any]) -> None:  # noqa: F811
    from app.db.session import execute
    from app.pipeline.common import page_texts

    book = upload(case["id"], synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("system:llm") as c:
        span = one(c, "SELECT * FROM segment_span WHERE book_id = :b AND code = 'M14' ORDER BY start_page LIMIT 1", {"b": book["id"]})
        execute(c, "DELETE FROM statement WHERE span_id = :s", {"s": span["id"]})
        base = {"c": case["id"], "cs": span["charge_sheet_id"], "s": span["id"], "b": book["id"], "p": span["start_page"]}
        for maker, extra, quote in (("Witness One", "recorded_on = NULL", "Statement of Witness One"),
                                    ("Witness One", "recorded_on = DATE '2002-04-12'", "dated 12/04/2002"),
                                    ("Witness One", "recorded_by = 'Sample Officer'", "Before me")):
            col, val = extra.split(" = ")
            execute(c, f"""INSERT INTO statement (case_id, charge_sheet_id, span_id, book_id, page_ref, value_as_written, created_by, kind, maker, {col})
                           VALUES (:c, :cs, :s, :b, :p, :q, 'llm:claude-test-double', '161', :m, {val})""", {**base, "q": quote, "m": maker})
        assert s8b_llm.tidy_statements(c, span, page_texts(c, book["id"])) == 2
        got = rows(c, "SELECT maker, recorded_on, recorded_by, start_page, end_page, value_as_written, full_text FROM statement WHERE span_id = :s", {"s": span["id"]})
    assert len(got) == 1 and got[0]["maker"] == "Witness One" and str(got[0]["recorded_on"]) == "2002-04-12" and got[0]["recorded_by"] == "Sample Officer"
    assert got[0]["value_as_written"] == "Statement of Witness One" and (got[0]["start_page"], got[0]["end_page"]) == (span["start_page"], span["end_page"])
    assert got[0]["full_text"] and "Witness One" in got[0]["full_text"]              # what was said, copied from the stored page


def test_the_models_sub_list_rows_are_stored_under_their_parent_row(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """The bug of 1 December 2026: every sub-list row was given the parent's fixed 'kind' and refused by the database."""
    book = upload(case["id"], synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("t") as c:
        page = scalar(c, "SELECT start_page FROM segment_span WHERE book_id = :b AND code = 'M14' ORDER BY start_page LIMIT 1", {"b": book["id"]})

    def answer(content: Any, schema: Any, **kw: Any) -> llm.LLMResult:
        if "segment M14" not in (kw.get("stable") or "") or f"[[file page {page}]]" not in content[0]["text"]:
            return llm.LLMResult({"rows": []}, "claude-test-double", 1, 1, "end_turn")
        quote = "Statement of Witness One"
        return llm.LLMResult({"rows": [
            {"table": "statement", "page": page, "quote": quote, "fields": [{"name": "maker", "value": "Witness One"}]},
            {"table": "statement_mention", "page": page, "quote": quote,
             "fields": [{"name": "person_name", "value": "Witness One"}, {"name": "sentence", "value": quote}]}]}, "claude-test-double", 1, 1, "end_turn")

    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "model_name", lambda: "claude-test-double")
    monkeypatch.setattr(llm, "complete_json", answer)
    with unit_of_work("system:llm") as c:
        stats = s8b_llm.extract_parts(c, book["id"]).stats
        got = rows(c, """SELECT m.person_name, st.maker, st.kind, st.full_text IS NOT NULL AS has_text FROM statement_mention m
                         JOIN statement st ON st.id = m.statement_id WHERE m.created_by LIKE 'llm:%'""")
        assert stats["refused_by_database"] == 0 and stats["kept"] == 2
        assert got == [{"person_name": "Witness One", "maker": "Witness One", "kind": "161", "has_text": True}]
        # the repair stage reads again only a paper whose sub-list is still empty: none is, so no call is made
        assert s8b_llm.extract_parts(c, book["id"], only_missing_sublists=True).stats["calls"] <= 1
        # READ ONCE: a second run calls the model for no paper it has read, and the rules do not put their rows back beside its rows
        calls_before = scalar(c, "SELECT count(*) FROM llm_call")
        again = s8b_llm.extract_parts(c, book["id"]).stats
        assert again["calls"] == 0 and scalar(c, "SELECT count(*) FROM llm_call") == calls_before
        span_id = scalar(c, "SELECT span_id FROM statement WHERE created_by LIKE 'llm:%' LIMIT 1")
        base = one(c, "SELECT case_id, charge_sheet_id, book_id, page_ref FROM statement WHERE span_id = :s", {"s": span_id})
        c.exec_driver_sql("""INSERT INTO alip.statement (case_id, charge_sheet_id, span_id, book_id, page_ref, value_as_written, created_by, kind, maker)
                             VALUES (%s, %s, %s, %s, %s, 'Statement of Witness One', 'rule:statement_161', '161', '[not read]')""",
                          (base["case_id"], base["charge_sheet_id"], span_id, base["book_id"], base["page_ref"]))     # what the bug left behind
        rules = runner.s8_extract.run(c, book["id"]).stats
        assert rules["rule_rows_removed_beside_the_models"] >= 1 and rules["spans_already_read_by_the_model"] >= 1
        assert rows(c, "SELECT split_part(created_by, ':', 1) AS by FROM statement WHERE span_id = :s", {"s": span_id}) == [{"by": "llm"}]


def test_a_model_stage_whose_calls_fail_says_so_and_stops(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    book = upload(case["id"], synth.BUNDLE_PAGES)
    runner.run_pending()
    calls: list[int] = []

    def no_credit(content: Any, schema: Any, **kw: Any) -> llm.LLMResult:
        calls.append(1)
        return llm.LLMResult(None, "claude-test-double", error="API error 400: SYNTHETIC: credit balance is too low")

    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "model_name", lambda: "claude-test-double")
    monkeypatch.setattr(llm, "complete_json", no_credit)
    with unit_of_work("system:llm") as c:
        result = s8b_llm.extract_parts(c, book["id"])
    assert len(calls) == 3                                                     # three failures in a row: the stage stops calling
    assert result.warnings and "FAILED on 3 call(s)" in result.warnings[0] and "credit balance" in result.warnings[0]
    assert result.stats["model_calls_failed"] == 3
    with unit_of_work("t") as c:
        assert scalar(c, "SELECT count(*) FROM issue WHERE kind = 'llm_calls_failed' AND severity = 'high' AND status = 'open'") == 1
    assert events  # the job-level wording is the runner's: a stage with warnings is logged at level 'warn'
