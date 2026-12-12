"""A panchnama with a heading and no number, told in running text (D-53, 11 December 2026). SYNTHETIC papers in the layouts
of the second real case: its two witnesses are never articles, a search that seized nothing is no seizure, the second copy
of a panchnama is not a second seizure."""

from __future__ import annotations

from typing import Any

import pytest

from app.db.session import execute, one, rows, unit_of_work
from app.pipeline import s9_memos, s9_seizure, s9b_memo_spans
from app.pipeline.common import page_texts
from tests.test_pipeline_e2e import case, upload  # noqa: F401  (case is a fixture)

HEAD = "TYPED COPY - CORRECTED\nPage {} of 99 [Handwritten: 12]\n"
TABLE = "PANCHNAMA\nSr.No. Name Age Occupation Residing at\n(1) Fatesinh Synthmorarbhai 56 Business Sample Society, Tithal\nSynthakor Road.\n(2) Divyesh Synthkapadiya 46 Service Sample Apartment, Flat\n"
NOTE = ["{}" + TABLE + "That, the above-named Panch appeared today at the office of the Manager.",
        "{}the manager produced the original Sample Trade contract note no. LBL/NSC/2001-2002/0006925 printed in black ink.\nIt was kept in a brown cover and seized for the police\ninvestigation.\n"
        "Date: 22/12/03 Hour: 15/05 to 15/30.\n(1) Sd/- illegible\n(2) Sd/- illegible"]
SEARCH = ["{}PANCHNAMA\nApplication no. Name: Caste: Age:\n1. Dharmesh Synthpanchal, 24, Mechanic, Andheri East, Sample Road,\n2. Sunil Synthnayak, 36, contractor, M.V. Road, Sample Town\nIn this way, today the Panch were taken to the house.",
          "{}Upon inspection, no incriminating documents relevant to the case were found,\nand no items were seized by the police.\nDate: 22.10.2003 Between 16.00 to 17:30 hours"]
SIGNS = ["{}Panchanamu\n1. Prakash Synthbhanushali, Age: 42, Occupation: Business\nThe accused was shown these documents, which he identified:\n1. Security 10.70% G.O.I. 2020 dated 20.07.2001.\n2. Transfer letter dated 21.05.2001.\n"
         "Six blank sheets were signed by the accused and securely sealed in our presence.\nDate: 25.06.2003 Time: 13:00\nWitnesses:\n1. Prakash P. Synthbhanushali"]
SITE = ["{}Panchnama\n1) Dhansukh Synthmodi\n- Age: 56\nOn the second floor is the board room.\nDate: 20-07-2002"]
LIST = ["{}PANCHNAMA\n1. Ravi Synthshah, 33, clerk, Sample Town\nThe following articles were found and seized:\n1) One cheque book of Sample Bank.\n2) One letter dated 01/02/2002.\nDate: 01/03/2002"]


def pages(*papers: tuple[str, list[str]]) -> tuple[list[dict[str, Any]], list[str]]:
    out, fp = [], 0
    for n, (code, texts) in enumerate(papers):
        for t in texts:
            fp += 1
            out.append({"fp": fp, "text": HEAD.format(fp) + t.format(""), "family": code in ("M22", "M23"), "panchnama": code in ("M22", "M23", "M24"), "span": n, "skip": False})
    return out, [p["text"] for p in out]


ALL = (("M22", SEARCH), ("M23", NOTE), ("M24", SIGNS), ("M23", NOTE), ("M21", SITE), ("M23", LIST))


def test_what_each_panchnama_says_was_done() -> None:
    got = s9_memos.group_memos(pages(*ALL)[0])
    assert [(m["pages"][0]["fp"], m["pages"][-1]["fp"], m["outcome"], m["copy_of"]) for m in got] == [(1, 2, "nothing", None), (3, 4, "seized", None), (5, 5, "seized", None), (6, 7, "seized", 3), (9, 9, "seized", None)]
    assert [m["date_line"][:16] for m in got] == ["Date: 22.10.2003", "Date: 22/12/03 H", "Date: 25.06.2003", "Date: 22/12/03 H", "Date: 01/03/2002"]
    # only a list the paper itself calls seized is read by the rules: never the witnesses, never papers shown to the accused
    assert [[i["description"] for i in m["articles"]["items"]] for m in got] == [[], [], [], [], ["One cheque book of Sample Bank.", "One letter dated 01/02/2002."]]


def test_a_witness_is_a_person_and_an_article_is_not() -> None:
    for who in ("Dharmesh Kishore Synthpanchal, 24, Mechanic, Andheri East", "Fatesinh Synthmorarbhai 56 Business Valsad", "Panch One, age 48 years", "Shri A. Synth"):
        assert s9_memos.is_person(who), who
    for what in ("One cheque book of Sample Bank, 24 leaves", "Contract Note No. 6577 dated 21.5.2001", "Cheque No. 984100 dt. 21.5.01 for Rs. 5,000/-", "One computer floppy, 12, with a black cover",
                 "File No. 6 Sample and Company 24 papers"):
        assert not s9_memos.is_person(what), what


def test_the_seizure_list_holds_the_seizures_only(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    pg, texts = pages(*ALL)
    b = upload(case["id"], texts)["id"]
    from app.pipeline import runner

    runner.run_pending()
    with unit_of_work("t") as c:
        # the labels as the model gives them on such papers, and the rows an earlier reading had left
        execute(c, "DELETE FROM tally WHERE seized_item_id IN (SELECT id FROM seized_item WHERE book_id = :b)", {"b": b})
        execute(c, "DELETE FROM doc_identifier WHERE seized_item_id IN (SELECT id FROM seized_item WHERE book_id = :b)", {"b": b})
        execute(c, "DELETE FROM seized_item WHERE book_id = :b", {"b": b})
        execute(c, "DELETE FROM charge_sheet_seizure", {})
        execute(c, "UPDATE panchnama SET seizure_id = NULL", {})
        execute(c, "UPDATE panch SET seizure_id = NULL", {})
        execute(c, "DELETE FROM seizure WHERE book_id = :b", {"b": b})
        execute(c, "UPDATE issue SET span_id = NULL", {})
        for t in ("panch", "panchnama", "chunk", "statement_mention", "statement", "custody_event", "fact_source", "charge_sheet_accused", "charge_sheet_witness", "charge_sheet_offence", "charge_sheet_property",
                  "fact_event", "annexure_document", "complainant", "fir_section"):
            execute(c, f"DELETE FROM {t} WHERE book_id = :b", {"b": b})
        for t in ("tally", "handover_item"):
            execute(c, f"DELETE FROM {t}" + (" WHERE handover_item_id IN (SELECT id FROM handover_item WHERE book_id = :b)" if t == "tally" else " WHERE book_id = :b"), {"b": b})
        execute(c, "DELETE FROM segment_span WHERE book_id = :b", {"b": b})
        cs = one(c, "SELECT charge_sheet_id AS i FROM charge_sheet_extent WHERE book_id = :b LIMIT 1", {"b": b})["i"]
        span: dict[int, int] = {}
        for n, (code, ts) in enumerate(ALL):
            own = [p["fp"] for p in pg if p["span"] == n]
            assert len(own) == len(ts)
            span[own[0]] = one(c, "INSERT INTO segment_span (charge_sheet_id, book_id, code, start_page, end_page, suggested_by) VALUES (:cs, :b, :c, :s, :e, 'llm:x') RETURNING id",
                               {"cs": cs, "b": b, "c": code, "s": own[0], "e": own[-1]})["id"]
        for fp, who, by in ((1, "Dharmesh Synthpanchal, 24, Mechanic, Andheri East", "rule:seizure_item_line"), (6, "Fatesinh Synthmorarbhai 56 Business Sample Society", "llm:x")):
            z = one(c, "INSERT INTO seizure (case_id, memo_no, span_id, book_id, page_ref, start_page, end_page, created_by, source_code) VALUES (:c, :n, :s, :b, :p, :p, :p, 'rule:seizure_memo', 'M23') RETURNING id",
                    {"c": case["id"], "n": f"[not stated] p. {fp}", "s": span[fp], "b": b, "p": fp})["id"]
            execute(c, "INSERT INTO seized_item (seizure_id, item_no_as_written, description, item_kind, span_id, book_id, page_ref, created_by) VALUES (:z, '1', :d, 'other', :s, :b, :p, :by)",
                    {"z": z, "d": who, "s": span[fp], "b": b, "p": fp, "by": by})
        assert len(page_texts(c, b)) == 9
        stats = s9_seizure.run(c, b).stats
        s9b_memo_spans.run(c, b)
        assert (stats["panchnamas_that_seized_nothing"], stats["copies_of_a_panchnama"], stats["false_memos_removed"]) == (1, 1, 2)
        assert [(z["memo_no"], z["start_page"], z["end_page"]) for z in rows(c, "SELECT memo_no, start_page, end_page FROM seizure WHERE book_id = :b ORDER BY start_page", {"b": b})] == [
            ("dated 22/12/2003", 3, 4), ("dated 25/06/2003", 5, 5), ("dated 01/03/2002", 9, 9)]
        assert [i["description"] for i in rows(c, "SELECT description FROM seized_item WHERE book_id = :b ORDER BY id", {"b": b})] == ["One cheque book of Sample Bank.", "One letter dated 01/02/2002."]
        assert one(c, "SELECT code FROM segment_span WHERE id = :i", {"i": span[5]})["code"] == "M24"                      # specimen signatures keep their own name
        assert one(c, "SELECT count(*) AS n FROM issue WHERE kind = 'seizure_memo_without_items' AND status = 'open'")["n"] == 2   # told in running text: said, never guessed
        # what a person or the model adds under such a memo stays when the list is read again
        z = one(c, "SELECT id, span_id FROM seizure WHERE start_page = 3 AND book_id = :b", {"b": b})
        execute(c, "INSERT INTO seized_item (seizure_id, item_no_as_written, description, item_kind, span_id, book_id, page_ref, created_by) VALUES (:z, '[not numbered]', 'contract note no. LBL/NSC/2001-2002/0006925', 'contract_note', :s, :b, 4, 'llm:x')",
                {"z": z["id"], "s": z["span_id"], "b": b})
        s9_seizure.run(c, b)
        assert one(c, "SELECT count(*) AS n FROM seized_item WHERE book_id = :b", {"b": b})["n"] == 3
