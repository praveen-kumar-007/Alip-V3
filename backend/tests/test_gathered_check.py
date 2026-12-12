"""ALIP gathers, Claude decides (D-46): the loose search, and the check that reads five articles at a time. The model is a
SCRIPTED stand-in: these tests prove what is gathered, what is sent and what is recorded, not what a real model reads.
All papers are SYNTHETIC."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from app import llm
from app.db.session import execute, one, rows, unit_of_work
from app.pipeline import loose_search as ls
from app.pipeline import runner
from app.pipeline import s13_seizure_check as chk
from app.services import seizure_check
from tests import synth
from tests.test_pipeline_e2e import REVIEWER, case, upload  # noqa: F401  (case is a fixture)
from tests.test_seizure_check import EXTRA, keys_for, page


# --------------------------------------------------------------------------- pure
def ready_of(texts: dict[tuple[int, int], tuple[str, str]], memo: set[tuple[int, int]] | None = None) -> ls.Ready:
    """{(book, page): (file name, text)}"""
    pages = {}
    for (b, fp), (name, text) in texts.items():
        p = page(text, book=b, fp=fp)
        p.file_name = name
        pages[(b, fp)] = p
    return ls.make_ready(pages, memo or set(), [])


def got(line: str, ready: ls.Ready, item_no: str = "9", **kw: Any) -> list[tuple[int, int]]:
    item = {"description": line, "item_no_as_written": item_no}
    return ls.gather(item, keys_for(line, []), ready, kw.pop("meaning", []), **kw)[0]


def filler(book: int, n: int) -> dict[tuple[int, int], tuple[str, str]]:
    return {(book, i): ("filler.pdf", f"Synthetic correspondence sheet {i} about unrelated matters of the society") for i in range(1, n + 1)}


def test_each_way_of_looking_brings_its_page_in_by_itself() -> None:
    """The strict search wanted several fields to agree; here one is enough, whatever else does not agree."""
    texts = filler(1, 150) | {
        (2, 1): ("HTS_Ledger.pdf", "Period Trans Date Jrnal Amount D C 2001010 PUR OF SEC"),            # only the file's short form names it
        (3, 1): ("scan3.pdf", "Cheque 0 16-105 paid"),                                             # the number, spaced, with a leading zero
        (4, 1): ("scan4.pdf", "Certificate serial 7753219"),                                       # one digit read wrongly
        (5, 1): ("scan5.pdf", "[Handwritten in red ink: \"ART-1879-A-2\"] cover"),                    # a police mark, only in the typist's note
        (6, 1): ("scan6.pdf", "[handwritten page no.:] 28\nOffice note of the bank"),               # the sheet number the memo gives
        (7, 1): ("scan7.pdf", "BRS as on 31 March"),                                              # another name of the same paper
        (8, 1): ("scan8.pdf", "Hooghly Vyapar account"),                                           # another spelling of a name
        (9, 1): ("scan9.pdf", "Paid on 05/03/2001"),
    }
    r = ready_of(texts)
    assert (2, 1) in got("Ledger of Home Trade Synth with the bank", r) and (2, 1) in got("the transactions done by Home Trade Synthetic Company", ready_of(texts | {(2, 1): ("HTL_Ledger.pdf", "x")}))
    assert (3, 1) in got("Cheque No. 016105", r)
    assert (4, 1) in got("Certificate No. 7753210", r)
    assert (5, 1) in got("One black register", r, item_no="2", series={("1879", "A")})
    assert (6, 1) in got("Note-sheet, Page Nos. 26, 27, 28", r)
    assert (7, 1) in got("Copy of the Bank Reconciliation Certificate", r)
    assert (8, 1) in got("Letter to Hoogly Vyapar", r)
    assert (9, 1) in got("Receipt dt. 5.3.2001", r) and (9, 1) in got("Receipt dt. 3.5.2001", r)         # day and month changed over
    assert (1, 77) in got("Receipt", r, meaning=[(1, 77)])                                           # near in meaning alone


def test_no_article_goes_without_pages_and_the_memos_own_pages_never_go() -> None:
    r = ready_of(filler(1, 30) | {(2, 1): ("a.pdf", "Opening page of a synthetic paper"), (2, 2): ("a.pdf", "Cheque No. 984100 listed in the seizure memo")}, memo={(2, 2)})
    assert got("zzz qqq", r)                                                                       # nothing agrees: still not empty-handed
    assert (2, 2) not in got("Cheque No. 984100", r)                                              # rule R1
    many = got("synthetic correspondence sheet", ready_of(filler(1, 400)), limit=60)
    assert 60 <= len(many) <= 80                                                                  # the pages asked for, and the page after the best


def test_the_parts_of_the_loose_rules() -> None:
    assert ls.sheets_in_line("letters, Page Nos. 131 to 134 and page 9") == [131, 132, 133, 134, 9]
    assert ls.sheets_on('[Hand-written at top: "130" (Marathi numerals, written heavily); "143" (top right corner)]') == {130, 143}
    assert ls.mark_parts("ART-1878-A-2") == ls.mark_parts("Art 1878 A-2") == ("1878", "A", "2")
    assert ls.numbers_in_line("Cheque 016105 for Rs. 5,59,419.44 dated 19/03/2002 of 2001") == ["16105"]   # not the amount, the date or the year
    assert ls.one_digit_off("7753210", "7753219") and not ls.one_digit_off("7753210", "77532")
    assert ls.skeleton("Hoogly") == ls.skeleton("Hooghly") and ls.skeleton("Sheth") == ls.skeleton("Seth")
    r = ready_of({(1, 1): ("a.pdf", '["ART-1879-A-3"] minute book'), (1, 2): ("a.pdf", '["ART-1879-A-2"] register')})
    assert ls.memo_series(r, [("3", [(1, 1)])]) == {("1879", "A")} and ls.memo_series(r, [("4", [(1, 1)])]) == set()
    beside = ls.neighbours([(4, [(5, 20)]), (9, [(5, 40)])], 6)
    assert beside[:2] == [(5, 20), (5, 40)] and (5, 21) in beside and (5, 39) in beside


# --------------------------------------------------------------------------- with a case
def prepared(case_id: int) -> dict[str, Any]:
    book = upload(case_id, synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("t") as c:
        cs = one(c, "SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b", {"b": book["id"]})["charge_sheet_id"]
    supp = upload(case_id, synth.SUPPLEMENTARY_PAGES + EXTRA, kind="supplementary", received_on=date(2003, 5, 2), for_charge_sheet_id=cs)
    runner.run_pending()
    with unit_of_work("t") as c:                                                  # as if the ordinary tally had found nothing
        execute(c, "DELETE FROM tally_reference WHERE tally_id IN (SELECT id FROM tally WHERE seized_item_id IS NOT NULL)")
        execute(c, "UPDATE tally SET status = 'NOT_SUPPLIED', handover_item_id = NULL, pass_no = NULL, similarity = NULL, matched_on = NULL, supplied_text = NULL "
                   "WHERE seized_item_id IS NOT NULL")
        items = chk.targets(c, case_id, None)
        assert len(items) == 4
        letter = one(c, "SELECT p.file_page FROM page p JOIN page_ocr o ON o.page_id = p.id WHERE p.book_id = :b AND o.text LIKE '%CD marked ALIP-B%' LIMIT 1", {"b": supp["id"]})["file_page"]
        memo_page = one(c, "SELECT book_id, coalesce(start_page, page_ref) AS p FROM seizure")
    return {"supp": supp["id"], "items": items, "letter": letter, "memo": (memo_page["book_id"], memo_page["p"])}


def turn_on(monkeypatch: pytest.MonkeyPatch, many: Any) -> None:
    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "model_name", lambda: "claude-test-double")
    monkeypatch.setattr(llm, "complete_many", many)
    monkeypatch.setattr(llm, "complete_json", lambda *a, **k: pytest.fail("the gathered check goes as a batch"))


def tags_of(call: dict[str, Any]) -> dict[str, str]:
    text = call["content"][-1]["text"].split("Its articles (tag")[1]
    return {ln.split(":")[0]: ln for ln in text.splitlines() if ln.startswith("A")}


def test_alip_gathers_claude_decides_and_may_ask_for_a_paper(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    case_id = case["id"]
    d = prepared(case_id)
    first: list[dict[str, Any]] = []
    second: list[dict[str, Any]] = []

    def many(calls: list[dict[str, Any]], on_wait: Any = None) -> list[llm.LLMResult]:
        out = []
        for c in calls:
            assert c["effort"] == "high"
            if c["schema"] is chk.GATHER_SCHEMA:
                first.append(c)
                tags = tags_of(c)
                assert 1 <= len(tags) <= 5                                         # five articles at the most
                assert "THE LIST OF ALL PAPERS" in c["stable"] and f"book {d['supp']} " in c["stable"]
                assert f"[[book {d['memo'][0]} page {d['memo'][1]} |" not in c["content"][0]["text"]      # the memo's own page is never given
                # Claude finds no place for the CD in what was gathered, and asks for the letter by the list of papers
                answer = [{"tag": t, "places": [], "open_papers": [{"book": d["supp"], "first_page": d["letter"], "last_page": d["letter"], "reason": "a letter about a CD"},
                                                                   {"book": 999, "first_page": 1, "last_page": 2, "reason": "no such file"}] if "CD" in ln else []} for t, ln in tags.items()]
                out.append(llm.LLMResult({"articles": answer}, "claude-test-double", 1000, 100, "end_turn"))
            else:
                second.append(c)
                assert c["stable"] == chk.RULES and f"[[book {d['supp']} page {d['letter']} |" in c["content"][1]["text"]          # the asked-for page was opened
                assert "asked to be opened: a letter about a CD" in c["content"][0]["text"]
                out.append(llm.LLMResult({"status": "FOUND", "ocr_uncertain": False, "searched_for": ["CD"], "reason": "the letter returns the CD", "mentions": [], "near_misses": [],
                                          "documents": [{"book": d["supp"], "page": d["letter"], "last_page": d["letter"], "quote": "We return the CD marked ALIP-B",
                                                         "date_as_written": "", "undated": True, "matched_fields": ["description"], "form": "original"}]},
                                         "claude-test-double", 500, 50, "end_turn"))
        return out

    turn_on(monkeypatch, many)
    with unit_of_work("reviewer1") as c:
        est = seizure_check.gathered_estimate(c, case_id, None)
        started = seizure_check.start(c, REVIEWER, case_id, None)                   # the default since 10 December 2026
    assert started["method"] == "gathered" and est["articles"] == len(d["items"]) and est["usd_high"] >= est["usd_low"]
    assert dict(runner.run_pending())[started["job_id"]] == "done"
    assert len(first) == -(-len(d["items"]) // 5) and len(second) == 1                # only the article with something to open is read again
    with unit_of_work("t") as c:
        res = rows(c, "SELECT k.*, si.description FROM seizure_check k JOIN seized_item si ON si.id = k.seized_item_id")
        run = one(c, "SELECT method, effort, stats FROM seizure_check_run WHERE id = :r", {"r": started["run_id"]})
        rep = seizure_check.report(c, case_id)
    assert len(res) == len(d["items"])                                                # every open article has a result
    cd = next(r for r in res if "CD" in r["description"])
    assert cd["status"] == "FOUND" and "words verified on the page" in cd["documents"][0]["verified"]
    assert cd["search"]["method"] == "gathered" and cd["search"]["papers_asked_for"][0]["page"] == d["letter"]
    other = next(r for r in res if "CD" not in r["description"])
    assert other["status"] == "NOT_FOUND" and "ALIP gathered" in other["reason"] and other["search"]["gathered"] and other["search"]["pages_gathered"] > 0
    assert (run["method"], run["effort"]) == ("gathered", "high") and run["stats"]["papers_asked_for_not_in_the_case"] == 1
    item = next(i for i in rep["items"] if i["seized_item_id"] == other["seized_item_id"])
    assert item["pages_gathered"] == other["search"]["pages_gathered"] and item["method"] == "gathered" and rep["method"] == "gathered"


def test_an_article_the_model_never_answers_for_waits_for_a_person(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    case_id = case["id"]
    d = prepared(case_id)
    asked: list[int] = []

    def many(calls: list[dict[str, Any]], on_wait: Any = None) -> list[llm.LLMResult]:
        out = []
        for c in calls:
            tags = tags_of(c)
            asked.append(len(tags))
            if len(asked) == 1 and len(tags) > 1:                                    # the first answer is cut off for length
                out.append(llm.LLMResult(None, "claude-test-double", 10, 64000, "max_tokens", error="cut off"))
            else:                                                                  # the CD is left out of every answer
                out.append(llm.LLMResult({"articles": [{"tag": t, "places": [], "open_papers": []} for t, ln in tags.items() if "CD" not in ln]}, "claude-test-double", 10, 10, "end_turn"))
        return out

    turn_on(monkeypatch, many)
    with unit_of_work("reviewer1") as c:
        started = seizure_check.start(c, REVIEWER, case_id, None)
    assert dict(runner.run_pending())[started["job_id"]] == "done"
    assert len(asked) >= 3                                                            # asked again in halves, then the one left out by itself
    with unit_of_work("t") as c:
        res = rows(c, "SELECT k.status, k.reason, si.description FROM seizure_check k JOIN seized_item si ON si.id = k.seized_item_id")
        status = one(c, "SELECT t.status FROM tally t JOIN seized_item si ON si.id = t.seized_item_id WHERE si.description LIKE '%CD%'")["status"]
    assert len(res) == len(d["items"])
    assert all((r["status"] == "NEEDS_PERSON" and "Check again" in r["reason"]) if "CD" in r["description"] else r["status"] == "NOT_FOUND" for r in res)
    assert status == "NOT_SUPPLIED"                                                # never called found by a silence either
