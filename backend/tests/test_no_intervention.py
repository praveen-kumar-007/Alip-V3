"""An upload is analysed to the end by itself, and the system says exactly what it did not cover (the user's instruction
of 2 December 2026: "without intervention ... nothing should be missed"). SYNTHETIC papers and a scripted stand-in for the
language model; nothing here calls a real model."""

from __future__ import annotations

from typing import Any

import pytest

from app import llm
from app.db.session import rows, scalar, unit_of_work
from app.pipeline import runner, s8b_llm
from app.pipeline.s4b_index_tally import find_by_marks, find_named_part, find_row, page_marks
from app.services import completeness
from tests import synth
from tests.test_pipeline_e2e import case, events, upload  # noqa: F401  (case is a fixture)


# --------------------------------------------------------------------------- the police index, by the police's own marks
def test_the_serial_and_sheet_numbers_written_on_a_page_are_read_only_from_the_typists_note() -> None:
    assert page_marks("MARATHI TRANSLATION — TYPED COPY\n[handwritten:] S. No 97   [handwritten sheet no.:] 267\nO.No. 127/2002") == (97, 267)
    assert page_marks("[handwritten:] Sr. 107 [as read] [handwritten sheet no.:] 283\nFax: 0712-722897") == (107, 283)
    assert page_marks("(3) [handwritten sheet no.:] 551\n[letter handwritten in Marathi]") == (None, 551)
    assert page_marks("[handwritten:] S-140 [handwritten sheet no.:] 442\nNagpur\nStatement Date : 01/05/2002") == (140, 442)
    assert page_marks("Statement [handwritten:] [handwritten sheet no.:] 458\nS-146 C.I.D. Office, Sampletown")[0] == 146      # the mark on the next line
    assert page_marks("[handwritten:] specimen signatures S-1 to S-6 of the accused")[0] is None                               # a run of specimen marks
    assert page_marks("Sr. No.  Particulars  Page\n1  Forwarding report  1") == (None, None)          # the heading of a table is not a mark


def test_an_index_line_is_located_by_its_serial_mark_and_never_by_a_sheet_number() -> None:
    from app.pipeline.s4b_index_tally import consistent_marks

    marks = [{"book_id": 2, "page": 2, "serial": 97, "sheet": 267}, {"book_id": 2, "page": 3, "serial": None, "sheet": 268},
             {"book_id": 2, "page": 356, "serial": 154, "sheet": 610}, {"book_id": 2, "page": 358, "serial": 154, "sheet": 468},
             {"book_id": 2, "page": 367, "serial": 158, "sheet": 473}]
    by_serial = find_by_marks({"serial_no": "97", "printed_page": 381, "printed_page_to": 381}, marks)
    assert by_serial and (by_serial["result"], by_serial["book_id"], by_serial["page"]) == ("FOUND", 2, 2) and "index serial number 97" in by_serial["how"]
    one_place = find_by_marks({"serial_no": "154", "printed_page": 733, "printed_page_to": 733}, marks)
    assert one_place and (one_place["result"], one_place["page"], one_place["page_end"]) == ("FOUND", 356, 358)
    # The index gives line 133 the sheets 543-620, and a page carries sheet 610: that page is the statement S-154, not
    # line 133. The sheets on the pages and the sheets of the index are two numberings, so a sheet number places nothing.
    assert find_by_marks({"serial_no": "133", "printed_page": 543, "printed_page_to": 620}, marks) is None
    # the same serial at two places apart is put to a person, not asserted
    apart = find_by_marks({"serial_no": "97"}, [*marks, {"book_id": 2, "page": 300, "serial": 97, "sheet": None}])
    assert apart and apart["result"] == "PROBABLE" and "also stands at file p. 300" in apart["how"]
    # a mark far from the serials around it is something else written at the head of a page: it is dropped
    run_of = [{"book_id": 2, "page": 300 + i, "serial": 134 + i, "sheet": None} for i in range(6)] + [{"book_id": 2, "page": 303, "serial": 1, "sheet": None}]
    assert [m["serial"] for m in consistent_marks(run_of)] == [134, 135, 136, 137, 138, 139]
    # with no ground at all the line is said not found
    assert find_row({"particulars": "Letter", "doc_date_as_written": None, "serial_no": "140", "printed_page": 707, "printed_page_to": 710},
                    [], [], [], [], marks)["result"] == "NOT_FOUND"


def test_the_form_an_fir_and_a_complaint_are_located_by_their_own_number_or_maker() -> None:
    parts = [{"code": "M02", "book_id": 1, "page": 10, "page_end": 21, "numbers": {"150/2002"}},
             {"code": "M03", "book_id": 1, "page": 50, "page_end": 52, "numbers": {"97/2002"}},
             {"code": "M11", "book_id": 1, "page": 53, "page_end": 54, "numbers": set(), "person": "Sunil Chhatrapal Sampleton"}]
    fir = find_named_part({"particulars": "First Information Report No. 97/02 u/s 406, 420, 34 I.P.C"}, parts)
    assert fir and (fir["result"], fir["page"]) == ("FOUND", 50) and "97/2002" in fir["how"]
    assert find_named_part({"particulars": "First Information Report No. 101/2002"}, parts) is None            # another number: not this paper
    form = find_named_part({"particulars": "Charge-sheet No. 150/02"}, parts)
    assert form and form["page"] == 10
    complaint = find_named_part({"particulars": "Complaint - lodged by Sunil Sampleton"}, parts)
    assert complaint and complaint["page"] == 53 and "same person" in complaint["how"]


# --------------------------------------------------------------------------- the ledger
def test_the_ledger_counts_every_page_and_lists_what_was_not_covered(case: dict[str, Any]) -> None:  # noqa: F811
    book = upload(case["id"], synth.BUNDLE_PAGES)
    ran = runner.run_pending()                                                    # ONE upload; nothing else is asked of anybody
    assert [status for _job, status in ran] == ["waiting_review", "done"]
    stages = list(events(ran[1][0]))
    assert stages.index("llm_extract") < stages.index("llm_doubts") < stages.index("llm_second_pass") < stages.index("handover")
    assert stages.index("index_tally") < stages.index("llm_index") < stages.index("final_check")
    with unit_of_work("t") as c:
        d = completeness.case_completeness(c, case["id"])
        pages = completeness.page_ledger(c, book["id"])
    f = d["files"][0]
    assert (d["totals"]["files"], d["totals"]["pages"], f["pages"]["rows"]) == (1, 12, 12)
    assert f["pages"]["with_text"] == 11 and f["pages"]["blank"] == 1 and f["not_covered"]["pages_without_text"]["count"] == 0
    assert f["not_covered"]["pages_without_label"]["shown"] == [9]                # the one page the rules could not name
    assert f["papers"]["with_values"] >= 4 and f["papers"]["values_taken"] > 10
    assert d["seizure"]["memos"] == 1 and d["seizure"]["articles"] == 4 and d["language_model_on"] is False
    # not complete, and it says why, in words
    assert d["complete"] is False and any("have no label" in r for r in d["not_complete_because"])
    assert any("wait for a person" in r for r in d["not_complete_because"])
    # one row per page: who read it, what it is, how many values cite it
    assert [p["file_page"] for p in pages] == list(range(1, 13))
    assert pages[6]["values_citing_this_page"] >= 4 and pages[6]["labels"][0]["code"] == "M23"      # the seizure memo, four articles
    assert pages[10]["is_blank"] and pages[10]["read_by"] is None


# --------------------------------------------------------------------------- the model as second reader where a check found a gap
def test_a_doubted_label_is_corrected_on_proof_and_an_index_line_is_placed_as_probable(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    from app.pipeline import s4b_index_tally, s8c_llm_review, s12b_doubts
    from app.services import review
    from tests.test_pipeline_e2e import REVIEWER

    book = upload(case["id"], synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("reviewer1") as c:
        cs = rows(c, "SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b", {"b": book["id"]})[0]["charge_sheet_id"]
        # the final report and its brief facts (file pp. 3-4) wrongly called a witness statement
        bad = review.create_span(c, REVIEWER, case["id"], book_id=book["id"], code="M14", start_page=3, end_page=4, charge_sheet_id=cs, confirm=False)
        assert s12b_doubts.run(c, book["id"]).stats.get("label_words_missing") == 1
    asked: list[str] = []

    def fake(content: list[dict[str, Any]], schema: dict[str, Any], **kw: Any) -> llm.LLMResult:
        text = (kw.get("stable") or "") + "\n" + next(b["text"] for b in content if b["type"] == "text")
        asked.append(text)
        if "A check found this against the label" in text:
            if "labelled M14" not in text:                                        # the other doubted labels of the synthetic file: the label stands
                code = text.split("are labelled ")[1].split(" ")[0]
                return llm.LLMResult({"code": code, "quote": "FORWARDING REPORT", "why": "as labelled"}, "claude-test-double", 100, 20, "end_turn")
            return llm.LLMResult({"code": "M02", "quote": "FINAL REPORT UNDER SECTION 173 CrPC", "why": "it is the final report form"}, "claude-test-double", 100, 20, "end_turn")
        if "INDEX LINES" in text:
            n = next(int(ln[1:ln.index("]")]) for ln in text.splitlines() if ln.startswith("[") and "BAIL APPLICATION" in ln)
            return llm.LLMResult({"placed": [{"line": "6", "paper": n, "quote": "BAIL APPLICATION"},
                                             {"line": "3", "paper": n, "quote": "words that are not in that paper"}]}, "claude-test-double", 100, 20, "end_turn")
        return llm.LLMResult({"rows": [], "pages": [], "items": []}, "claude-test-double", 10, 5, "end_turn")

    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "model_name", lambda: "claude-test-double")
    monkeypatch.setattr(llm, "complete_json", fake)
    with unit_of_work("system:llm") as c:
        got = s8c_llm_review.second_opinion(c, book["id"]).stats
    assert got["labels_in_doubt"] == 1 and got["relabelled_with_proof"] == 1      # only a doubt about WHAT the paper is goes to the model
    with unit_of_work("t") as c:
        span = rows(c, "SELECT code, suggested_by, confirmed_by, rule_name, note FROM segment_span WHERE id = :s", {"s": bad["id"]})[0]
        assert (span["code"], span["suggested_by"], span["confirmed_by"], span["rule_name"]) == ("M02", "llm:claude-test-double", None, "llm_second_opinion")
        assert "relabelled from M14 to M02" in span["note"]
        assert scalar(c, "SELECT count(*) FROM issue WHERE span_id = :s AND status = 'open' AND kind = 'label_words_missing'", {"s": bad["id"]}) == 0
        # it is to be read again under its new part, and only it
        assert scalar(c, "SELECT error FROM llm_call WHERE span_id = :s AND purpose = 'extract_parts' ORDER BY id DESC LIMIT 1", {"s": bad["id"]}).startswith("relabelled")
    # a label already given a second opinion is not asked about again (no second payment for the same question)
    with unit_of_work("system:llm") as c:
        assert s8c_llm_review.second_opinion(c, book["id"]).stats == {"labels_in_doubt": 0}

    # ---- the index: line 6 "Bail application" is placed by the model as PROBABLE; a placing without proof is not used
    with unit_of_work("system:llm") as c:
        c.exec_driver_sql("UPDATE alip.document_index_item SET found_result = 'NOT_FOUND', found_book_id = NULL, found_page = NULL, found_how = 'not found' WHERE serial_no IN ('6', '3')")
        placed = s8c_llm_review.locate_index_lines(c, case["id"]).stats
    assert placed["placed_as_probable"] == 1 and placed["answers_without_proof_not_used"] == 1
    with unit_of_work("t") as c:
        six = rows(c, "SELECT found_result, found_page, found_how FROM document_index_item WHERE serial_no = '6'")[0]
        three = rows(c, "SELECT found_result, found_how FROM document_index_item WHERE serial_no = '3'")[0]
    assert (six["found_result"], six["found_page"]) == ("PROBABLE", 10) and six["found_how"].startswith("placed by the language model")
    assert three["found_result"] == "NOT_FOUND" and "could not place it either" in three["found_how"]
    # the rules run again: what the model said stands where no rule finds the line, and nothing is asked twice
    calls = len(asked)
    with unit_of_work("system:llm") as c:
        s4b_index_tally.run(c, case["id"])
        assert s8c_llm_review.locate_index_lines(c, case["id"]).stats["index_lines_to_place"] == 0
        assert rows(c, "SELECT found_result FROM document_index_item WHERE serial_no = '6'")[0]["found_result"] == "PROBABLE"
    assert len(asked) == calls


# --------------------------------------------------------------------------- the model: a fault does not wait for an operator
def test_an_answer_too_long_is_asked_again_in_smaller_pieces_and_a_failed_call_is_tried_again_by_itself(
        case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    book = upload(case["id"], synth.BUNDLE_PAGES)
    runner.run_pending()                                                          # rules only: the model is off
    asked: list[tuple[int, int]] = []                                             # (pages in the request, tables asked for)
    state = {"network_down": True}

    def fake(content: list[dict[str, Any]], schema: dict[str, Any], **kw: Any) -> llm.LLMResult:
        text = (kw.get("stable") or "") + "\n" + next(b["text"] for b in content if b["type"] == "text")
        if "segment M02" not in text:
            if "segment M03" in text and state["network_down"]:
                return llm.LLMResult(None, "claude-test-double", error="network error: synthetic")
            return llm.LLMResult({"rows": [], "pages": [], "items": []}, "claude-test-double", 10, 5, "end_turn")
        n_pages, n_tables = text.count("[[file page "), text.count("\ntable ")
        asked.append((n_pages, n_tables))
        if n_pages > 1 or n_tables > 2:                                           # too much to answer in one go
            return llm.LLMResult(None, "claude-test-double", 100, 32000, "max_tokens", error="the answer was cut off (max_tokens); nothing from it was used")
        got = [{"table": "charge_sheet_accused", "page": 3, "quote": "1. Alpha Synthetic, aged 40, Share Broker",
                "fields": [{"name": "list", "value": "SENT_UP"}, {"name": "name", "value": "Alpha Synthetic"}]}] if "table charge_sheet_accused" in text and "[[file page 3]]" in text else []
        return llm.LLMResult({"rows": got}, "claude-test-double", 100, 50, "end_turn")

    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "model_name", lambda: "claude-test-double")
    monkeypatch.setattr(llm, "complete_json", fake)
    with unit_of_work("system:llm") as c:
        first = s8b_llm.extract_parts(c, book["id"])
    # the form's two pages were cut to single pages, and each single page was asked table by table until an answer fitted
    assert asked[0][0] == 2 and any(p == 1 and t > 2 for p, t in asked) and all(t >= 1 for _p, t in asked) and asked[-1][1] <= 2
    assert first.stats["split_and_read_again"] >= 3 and first.stats["model_calls_failed"] == 1    # only the network fault remains
    with unit_of_work("t") as c:
        assert scalar(c, "SELECT count(*) FROM charge_sheet_accused WHERE created_by LIKE 'llm:%' AND name = 'Alpha Synthetic'") == 1
        assert scalar(c, "SELECT count(*) FROM issue WHERE kind = 'llm_calls_failed' AND status = 'open'") == 1
        d = completeness.case_completeness(c, case["id"])
        assert [m["code"] for m in d["files"][0]["not_covered"]["model_not_done"]["shown"]] == ["M03"]      # the ledger names the paper not done

    # the second pass, by itself: the paper that failed is tried once more; nothing already read is asked again
    state["network_down"] = False
    before = len(asked)
    with unit_of_work("system:llm") as c:
        again = runner._second_pass(c, rows(c, "SELECT * FROM book WHERE id = :b", {"b": book["id"]})[0])
    assert len(asked) == before and again.stats["parts"]["spans"] == 1 and again.stats["failure_notices_no_longer_true_removed"] == 1
    with unit_of_work("t") as c:
        assert scalar(c, "SELECT count(*) FROM issue WHERE kind = 'llm_calls_failed' AND status = 'open'") == 0
        assert completeness.case_completeness(c, case["id"])["files"][0]["not_covered"]["model_not_done"]["count"] == 0
