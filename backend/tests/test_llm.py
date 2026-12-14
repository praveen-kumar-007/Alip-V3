"""The Claude-assisted stages, with the MODEL REPLACED BY A SCRIPTED STAND-IN.

No request leaves the machine in these tests. What they prove is the proof gate around the model: a row whose
quote is not on the cited page is thrown away however confident it looks; what survives is stored as an
unconfirmed suggestion in the model's name; nothing a person did is touched. They prove nothing about how well
the real model reads a charge sheet: that is measured on the server with real pages (docs/BUILD_STATUS.md).
"""

from __future__ import annotations

from typing import Any

import pytest

from app import llm
from app.db.session import one, rows, scalar, unit_of_work
from app.pipeline import runner, s8b_llm
from app.pipeline.s8b_llm import quote_on_page
from tests import synth
from tests.test_pipeline_e2e import REVIEWER, case, confirm_all, upload  # noqa: F401  (case is a fixture)


def test_quote_gate() -> None:
    page = "SEIZURE PANCHNAMA No. PN-1\n1. Cheque No. 984100 for Rs. 5,59,419.44\ndated 19/03/2002"
    assert quote_on_page("Cheque No. 984100 for Rs. 5,59,419.44", page)
    assert quote_on_page("cheque no. 984100  for rs. 5,59,419.44 dated", page)          # case, spacing and a line break ignored
    assert not quote_on_page("Cheque No. 984106", page)                                 # one digit different: not on the page
    assert not quote_on_page("Cheque No. 984100 for Rs. 5,59,419.45", page)
    assert not quote_on_page("the", page) and not quote_on_page("", page)               # too short to prove anything
    assert quote_on_page("पृष्ठ १४", "शीर्षक\nपृष्ठ 14")                                   # the script of digits is ignored, nothing else


def scripted(answers: dict[str, dict[str, Any]], seen: list[str]) -> Any:
    def fake(content: list[dict[str, Any]], schema: dict[str, Any], **kw: Any) -> llm.LLMResult:
        # the instructions that repeat from call to call come as `stable` (the part sent for the prompt cache)
        text = (kw.get("stable") or "") + "\n" + next(b["text"] for b in content if b["type"] == "text")
        seen.append(text)
        for marker, data in answers.items():
            if marker in text:
                return llm.LLMResult(data, "claude-test-double", 100, 50, "end_turn")
        return llm.LLMResult({"rows": [], "pages": [], "items": []}, "claude-test-double", 10, 5, "end_turn")
    return fake


def test_model_suggestions_pass_the_proof_gate_or_are_thrown_away(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    book = upload(case["id"], synth.BUNDLE_PAGES)
    runner.run_pending()                                                                # rules only: the model is off
    with unit_of_work("t") as c:
        assert scalar(c, "SELECT count(*) FROM llm_call") == 0
        assert s8b_llm.extract_parts(c, book["id"]).stats == {"skipped": "the language model is off; rules only"}

    seen: list[str] = []
    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "model_name", lambda: "claude-test-double")
    monkeypatch.setattr(llm, "complete_json", scripted({
        "which kind of paper": {"pages": [
            {"page": 9, "code": "M13", "quote": "Xerox copy of Cheque No. 984100", "starts_new_paper": True},
            {"page": 9, "code": "M28", "quote": "Statement of account of the bank", "starts_new_paper": True}]},   # words not on the page
        "segment M02": {"rows": [
            {"table": "charge_sheet_accused", "page": 3, "quote": "1. Alpha Synthetic, aged 40, Share Broker",
             "fields": [{"name": "list", "value": "SENT_UP"}, {"name": "name", "value": "Alpha Synthetic"}, {"name": "age", "value": "40"},
                        {"name": "occupation", "value": "Share Broker"}, {"name": "password_hash", "value": "x"}]},
            {"table": "charge_sheet_accused", "page": 3, "quote": "2. Gamma Invented, aged 55, Director",            # hallucinated
             "fields": [{"name": "list", "value": "SENT_UP"}, {"name": "name", "value": "Gamma Invented"}]},
            {"table": "charge_sheet_witness", "page": 8, "quote": "Statement of Witness One",                         # a page outside the span
             "fields": [{"name": "lw_no", "value": "9"}, {"name": "name", "value": "Witness One"}]},
            {"table": "app_user", "page": 3, "quote": "Police Station: Sample Town", "fields": [{"name": "username", "value": "x"}]},
            {"table": "charge_sheet_witness", "page": 4, "quote": "1. Witness One, Manager, Sample Bank",
             "fields": [{"name": "name", "value": "Witness One"}]},                                                  # lw_no missing: the database refuses
            {"table": "report_header", "page": 3, "quote": "Charge Sheet No. 116/2002     Date: 10/12/2002",
             "fields": [{"name": "report_date", "value": "10/12/2002"}]},
            {"table": "report_header", "page": 3, "quote": "Police Station: Sample Town",
             "fields": [{"name": "district", "value": "Mumbai"}]}]},                                                 # value not inside its own quote
        "seizure memo": {"items": [
            {"item_no": "1", "page": 7, "description": "Cheque No. 984100 for Rs. 5,59,419.44 dated 19/03/2002"},  # the rules already read it
            {"item_no": "5", "page": 7, "description": "One laptop computer of Dell make"}]},                        # not written anywhere
    }, seen))

    # --- classify: the X99 page gets a suggestion in the model's name; the invented one is discarded
    with unit_of_work("system:llm") as c:
        stats = s8b_llm.classify_pages(c, book["id"]).stats
    assert (stats["x99_pages"], stats["spans_suggested"], stats["discarded_no_proof"], stats["still_x99"]) == (1, 1, 1, 0)
    with unit_of_work("t") as c:
        span = one(c, "SELECT * FROM segment_span WHERE book_id = :b AND start_page = 9", {"b": book["id"]})
    assert (span["code"], span["suggested_by"], span["confirmed_by"], span["evidence_text"]) == (
        "M13", "llm:claude-test-double", None, "Xerox copy of Cheque No. 984100")
    assert "<papers>" in seen[0] and "[[file page 9]]" in seen[0]                       # paper text goes in as marked data

    # --- a machine can never confirm, whatever name it uses
    with unit_of_work("t") as c, pytest.raises(Exception, match="span_confirmed_by_a_person"):
        c.exec_driver_sql("UPDATE alip.segment_span SET confirmed_by = 'llm:claude-test-double', confirmed_at = now() WHERE id = %s", (span["id"],))

    # --- extract: from the spans as SUGGESTED (decision of 1 December 2026); nothing it stores is confirmed
    with unit_of_work("system:llm") as c:
        stats = s8b_llm.extract_parts(c, book["id"]).stats
    assert stats["spans"] > 0
    confirm_all(case["id"], book["id"])                                                # the seizure list below still needs a person
    m02 = [t for t in seen if "segment M02" in t]
    assert len(m02) == 1
    with unit_of_work("t") as c:
        call = one(c, "SELECT * FROM llm_call WHERE purpose = 'extract_parts' AND rows_returned > 0")
        accused = rows(c, "SELECT name, age, occupation, page_ref, value_as_written, created_by, confirmed_by FROM charge_sheet_accused WHERE created_by LIKE 'llm:%'")
        header = rows(c, "SELECT field, value_normalised, page_ref, created_by FROM fact_source WHERE created_by LIKE 'llm:%'")
        assert scalar(c, "SELECT count(*) FROM charge_sheet_witness WHERE created_by LIKE 'llm:%'") == 0
        assert scalar(c, "SELECT count(*) FROM check_fact_page_outside_span") == 0
    # 7 returned: 2 kept (one accused, one header field); 4 without proof (invented person, page outside the span,
    # table not allowed, header value not in its quote); 1 refused by the database (required field missing)
    assert (call["rows_returned"], call["rows_kept"], call["rows_discarded_no_proof"], call["rows_refused_by_database"]) == (7, 2, 4, 1)
    assert accused == [{"name": "Alpha Synthetic", "age": "40", "occupation": "Share Broker", "page_ref": 3,
                        "value_as_written": "1. Alpha Synthetic, aged 40, Share Broker", "created_by": "llm:claude-test-double", "confirmed_by": None}]
    assert header == [{"field": "report_date", "value_normalised": "2002-12-10", "page_ref": 3, "created_by": "llm:claude-test-double"}]
    assert stats["kept"] == 2 and stats["discarded_no_proof"] == 4 and stats["refused_by_database"] == 1

    # --- running it again replaces only its own unconfirmed rows: no duplicates, the rule rows untouched
    with unit_of_work("t") as c:
        rule_rows = scalar(c, "SELECT count(*) FROM charge_sheet_accused WHERE created_by LIKE 'rule:%'")
    with unit_of_work("system:llm") as c:
        s8b_llm.extract_parts(c, book["id"])
    with unit_of_work("t") as c:
        assert scalar(c, "SELECT count(*) FROM charge_sheet_accused WHERE created_by LIKE 'llm:%'") == 1
        assert scalar(c, "SELECT count(*) FROM charge_sheet_accused WHERE created_by LIKE 'rule:%'") == rule_rows

    # --- seizure items: the invented laptop is not on the page; the cheque is already listed by the rules
    with unit_of_work("system:llm") as c:
        from app.pipeline import s9_seizure

        s9_seizure.run(c, book["id"])
        stats = s8b_llm.seizure_items(c, book["id"]).stats
    assert (stats["returned"], stats["kept"], stats["discarded_no_proof"], stats["already_listed"]) == (2, 0, 1, 1)
    with unit_of_work("t") as c:
        assert scalar(c, "SELECT count(*) FROM seized_item WHERE description ILIKE '%laptop%'") == 0
        assert scalar(c, "SELECT count(*) FROM seized_item") == 4


def test_a_joined_unclassified_label_is_split_so_the_model_is_asked_about_every_page(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    # 13 December 2026 (Navsari, Varacha): join_pages had joined neighbouring X99 pages into one X99 label of many pages,
    # and classify_pages asked only about one-page X99 labels, so 480 pages were never put to the model.
    book = upload(case["id"], synth.BUNDLE_PAGES)
    runner.run_pending()                                                                # rules only: the model is off
    with unit_of_work("t") as c:
        before = scalar(c, "SELECT count(*) FROM segment_span WHERE book_id = :b AND code = 'X99'", {"b": book["id"]})
        cs = scalar(c, "SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b ORDER BY start_page LIMIT 1", {"b": book["id"]})
        joined = scalar(c, """INSERT INTO segment_span (charge_sheet_id, book_id, code, start_page, end_page, suggested_by, rule_name)
                              VALUES (:cs, :b, 'X99', 1, 3, 'rule:unclassified', 'unclassified') RETURNING id""", {"cs": cs, "b": book["id"]})
    seen: list[str] = []
    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "model_name", lambda: "claude-test-double")
    monkeypatch.setattr(llm, "complete_json", scripted({}, seen))                       # the model proposes nothing
    with unit_of_work("system:llm") as c:
        stats = s8b_llm.classify_pages(c, book["id"]).stats
    assert stats["x99_split"] == 1
    assert stats["x99_pages"] == before + 3                                             # pages 1, 2 and 3 are each asked about
    asked = "\n".join(seen)
    assert all(f"[[file page {p}]]" in asked for p in (1, 2, 3))
    with unit_of_work("t") as c:
        x99 = rows(c, "SELECT id, start_page, end_page FROM segment_span WHERE book_id = :b AND code = 'X99' AND start_page <= 3 ORDER BY start_page",
                   {"b": book["id"]})
    assert [(x["start_page"], x["end_page"]) for x in x99] == [(1, 1), (2, 2), (3, 3)]
    assert x99[0]["id"] == joined                                                       # nothing deleted: the label keeps its first page
    with unit_of_work("system:llm") as c:
        assert s8b_llm.split_x99(c, book["id"]) == 0                                    # a second run finds nothing to split
