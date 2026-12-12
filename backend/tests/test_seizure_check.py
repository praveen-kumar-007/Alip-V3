"""The seizure item check by rules R1-R9 (D-44). The model is a SCRIPTED stand-in: these tests prove the search, the
exact checks that every FOUND must pass, the tally that follows and the report; they do not prove what a real model
reads. All papers are SYNTHETIC."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from app import llm
from app.db.session import execute, one, rows, unit_of_work
from app.pipeline import runner, s11_tally
from app.pipeline import s13_seizure_check as chk
from app.services import seizure_check
from app.services.books import Refused
from tests import synth
from tests.test_pipeline_e2e import REVIEWER, case, upload  # noqa: F401  (case is a fixture)


# --------------------------------------------------------------------------- pure
def page(text: str, book: int = 1, fp: int = 5) -> chk.Page:
    p = chk.Page(book, fp, "synthetic.pdf", "supplementary", text)
    from app.domain.text import ascii_digits, paper_text
    from app.domain.values import find_dates, find_money

    p.plain = ascii_digits(paper_text(text))
    p.flat = p.plain.lower().replace(" ", "")
    p.dates = {d.value.isoformat() for d in find_dates(p.plain)}
    p.amounts = set(find_money(p.plain))
    p.words = {w.lower() for w in p.plain.replace(".", " ").split() if len(w) >= 4 and w[0].isalpha()}
    return p


def keys_for(line: str, numbers: list[tuple[str, str]], when: date | None = None) -> dict[str, Any]:
    item = {"description": line, "item_date": when, "amount": None, "details": {}, "item_date_as_written": None}
    return chk.item_keys(item, [{"id_kind": k, "value_norm": v, "value_as_written": v} for k, v in numbers])


def test_a_number_is_found_however_it_is_written() -> None:
    pat = chk.number_pattern("16105")
    assert pat is not None
    for written in ("Cheque No. 016105", "cheque 16 105 dated", "Chq. 16-105", "No.016105/-"):
        assert pat.search(written), written
    for other in ("161050", "216105", "16-1050"):
        assert not pat.search(other), other
    assert chk.number_pattern("12") is None                                       # too short to search alone
    p = page("धनादेश क्र. ९८४१००, Sample Bank")                                   # Devanagari digits
    k = keys_for("Cheque No. 984100", [("cheque", "984100")])
    assert chk.keys_on(p, k)["number"] == ["cheque no. 984100"]


def test_found_needs_the_date_or_for_an_undated_paper_a_second_field() -> None:
    line = "Cheque No. 984100 for Rs. 5,59,419.44 dated 19/03/2002 in the name of Alphasynth"
    k = keys_for(line, [("cheque", "984100")])
    dated = page("Original Cheque No. 984100\nPay Alphasynth Rs. 5,59,419.44\nDated 19/03/2002")
    other_date = page("Original Cheque No. 984100\nPay Alphasynth Rs. 5,59,419.44\nDated 19/02/2002", fp=6)
    undated = page("Original Cheque No. 984100\nPay Alphasynth Rs. 5,59,419.44", fp=7)
    undated_bare = page("Cheque No. 984100", fp=8)
    no_key = page("A cheque of Alphasynth\nDated 19/03/2002", fp=9)
    pages = {p.key: p for p in (dated, other_date, undated, undated_bare, no_key)}
    sent = set(pages)

    def doc(p: chk.Page, quote: str, when: str = "") -> dict[str, Any]:
        return {"book": p.book_id, "page": p.file_page, "last_page": p.file_page, "quote": quote, "date_as_written": when, "undated": not when,
                "matched_fields": [], "form": "original"}

    ok = chk.verify_document(doc(dated, "Original Cheque No. 984100", "19/03/2002"), k, pages, sent, set())
    assert ok["ok"] and not ok["undated"]
    near = chk.verify_document(doc(other_date, "Original Cheque No. 984100", "19/02/2002"), k, pages, sent, set())
    assert not near["ok"] and near["failure"] == "date"                             # R3 b: another date is never FOUND
    # the model calls a dated page undated: the page shows another date, so a person looks
    assert chk.verify_document(doc(other_date, "Original Cheque No. 984100"), k, pages, sent, set())["failure"] == "doubt"
    und = chk.verify_document(doc(undated, "Original Cheque No. 984100"), k, pages, sent, set())
    assert und["ok"] and und["undated"] and "number" in und["why"]                  # R3 c: number + amount / party
    assert chk.verify_document(doc(undated_bare, "Cheque No. 984100"), k, pages, sent, set())["failure"] == "doubt"
    assert chk.verify_document(doc(no_key, "A cheque of Alphasynth"), k, pages, sent, set())["failure"] == "doubt"   # no hard key
    assert chk.verify_document(doc(dated, "words that are not on the page"), k, pages, sent, set())["failure"] == "doubt"
    assert chk.verify_document(doc(dated, "Original Cheque No. 984100"), k, pages, set(), set())["failure"] == "doubt"   # not read
    assert chk.verify_document(doc(dated, "Original Cheque No. 984100", "19/03/2002"), k, pages, sent, {dated.key})["failure"] == "rejected"


def test_the_position_follows_the_checks_not_the_models_word() -> None:
    k = keys_for("Cheque No. 984100 dated 19/03/2002", [("cheque", "984100")])
    good = page("Original Cheque No. 984100\nDated 19/03/2002")
    wrong_date = page("Original Cheque No. 984100\nDated 19/02/2002", fp=6)
    ledger = page("Ledger of Alphasynth\n19/03/2002 By cheque 984100  5,000.00", fp=7)
    pages = {p.key: p for p in (good, wrong_date, ledger)}
    sent = set(pages)

    def ans(status: str, docs: list[chk.Page], **kw: Any) -> dict[str, Any]:
        return {"status": status, "ocr_uncertain": False, "searched_for": ["984100"], "reason": "synthetic", "mentions": kw.get("mentions", []),
                "near_misses": [], "documents": [{"book": p.book_id, "page": p.file_page, "last_page": p.file_page, "quote": p.text.splitlines()[0],
                                                  "date_as_written": p.text.splitlines()[-1].split()[-1], "undated": False, "matched_fields": ["cheque no."],
                                                  "form": "original"} for p in docs]}

    found = chk.decide(ans("FOUND", [good, wrong_date]), k, pages, sent, set())
    assert found["status"] == "FOUND" and [d["page"] for d in found["documents"]] == [5]
    assert [n["page"] for n in found["near_misses"]] == [6]                          # R5: the one that does not match is a near miss
    only_wrong = chk.decide(ans("FOUND", [wrong_date]), k, pages, sent, set())
    assert only_wrong["status"] == "NOT_FOUND" and only_wrong["near_misses"][0]["reason"].startswith("the document is dated")
    mention = chk.decide(ans("MENTION_ONLY", [], mentions=[{"book": 1, "page": 7, "quote": "By cheque 984100", "what": "a ledger entry"}]),
                         k, pages, sent, set())
    assert mention["status"] == "MENTION_ONLY" and mention["mentions"][0]["page"] == 7
    invented = chk.decide(ans("MENTION_ONLY", [], mentions=[{"book": 1, "page": 7, "quote": "words not there", "what": "x"}]), k, pages, sent, set())
    assert invented["status"] == "NOT_FOUND"
    assert chk.decide(None, k, pages, sent, set(), "network error")["status"] == "NEEDS_PERSON"


# --------------------------------------------------------------------------- with a case
EXTRA = [
    "Letter dated 02/05/2003 from Sample Bank\nTo the Investigating Officer\nWe return the CD marked ALIP-B.",
    "Copy of Contract Note No. 7453 of Sample Brokers\nIssued to Alpha Synthetic\nContract Note No. 7413 attached",
]


def scripted(answers: dict[str, Any]) -> Any:
    """complete_many as a stand-in: the answer for the article whose line holds the key, in call order."""
    def fake(calls: list[dict[str, Any]], on_wait: Any = None) -> list[llm.LLMResult]:
        out = []
        for c in calls:
            article = c["content"][0]["text"]
            assert c["stable"] == chk.RULES and c["effort"] == "high"
            key = next((k for k in answers if k in article), None)
            data = answers[key](c) if key else {"status": "NOT_FOUND", "documents": [], "mentions": [], "near_misses": [], "ocr_uncertain": False,
                                                   "searched_for": [], "reason": "nothing agrees"}
            out.append(llm.LLMResult(data, "claude-test-double", 100, 50, "end_turn"))
        return out
    return fake


def test_the_button_checks_every_article_not_found_and_the_tally_keeps_what_it_proved(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    case_id = case["id"]
    book = upload(case_id, synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("t") as c:
        cs = one(c, "SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b", {"b": book["id"]})["charge_sheet_id"]
    supp = upload(case_id, synth.SUPPLEMENTARY_PAGES + EXTRA, kind="supplementary", received_on=date(2003, 5, 2), for_charge_sheet_id=cs)
    runner.run_pending()

    with unit_of_work("t") as c:
        with pytest.raises(Refused, match="switched off"):
            seizure_check.start(c, REVIEWER, case_id, None)
        notes = one(c, "SELECT si.id, t.id AS tally_id FROM seized_item si LEFT JOIN tally t ON t.seized_item_id = si.id WHERE si.description LIKE '%7453%'")
        # the tally missed it (as it might on a real file): the line is not found, with no reference
        execute(c, "DELETE FROM tally_reference WHERE tally_id = :t", {"t": notes["tally_id"]})
        execute(c, "UPDATE tally SET status = 'NOT_SUPPLIED', handover_item_id = NULL, pass_no = NULL, similarity = NULL, matched_on = NULL, "
                   "supplied_text = NULL, confirmed_by = NULL WHERE id = :t", {"t": notes["tally_id"]})
        open_before = {r["id"] for r in chk.targets(c, case_id, None)}
        found_before = {r["id"] for r in rows(c, "SELECT si.id FROM seized_item si JOIN tally t ON t.seized_item_id = si.id WHERE t.status IN ('MATCHED','PARTIAL')")}
        target_page = one(c, "SELECT p.file_page FROM page p JOIN page_ocr o ON o.page_id = p.id WHERE p.book_id = :b AND o.text LIKE '%Contract Note No. 7453%' LIMIT 1",
                          {"b": supp["id"]})["file_page"]
    assert notes["id"] in open_before and not open_before & found_before          # never the found ones

    def notes_found(call: dict[str, Any]) -> dict[str, Any]:
        papers = call["content"][1]["text"]
        assert f"[[book {supp['id']} page {target_page} |" in papers                 # the search put the page in front of the model
        return {"status": "FOUND", "ocr_uncertain": False, "searched_for": ["7453", "7413"], "reason": "the contract notes themselves",
                "mentions": [], "near_misses": [],
                "documents": [{"book": supp["id"], "page": target_page, "last_page": target_page, "quote": "Contract Note No. 7453 of Sample Brokers",
                               "date_as_written": "", "undated": True, "matched_fields": ["contract note no.", "second contract note no."], "form": "xerox"}]}

    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "model_name", lambda: "claude-test-double")
    monkeypatch.setattr(llm, "complete_many", scripted({"7453": notes_found}))
    with unit_of_work("reviewer1") as c:
        started = seizure_check.start(c, REVIEWER, case_id, None, method="rules_search")
        assert started["articles"] == len(open_before)
        with pytest.raises(Refused, match="already waiting"):
            seizure_check.start(c, REVIEWER, case_id, None, method="rules_search")
        assert one(c, "SELECT max_attempts FROM job WHERE id = :j", {"j": started["job_id"]})["max_attempts"] == 1
    assert dict(runner.run_pending())[started["job_id"]] == "done"

    with unit_of_work("t") as c:
        got = one(c, "SELECT status, undated, memo_date_not_stated, documents, search FROM seizure_check WHERE seized_item_id = :s", {"s": notes["id"]})
        line = one(c, "SELECT status, pass_no, confirmed_by, matched_on FROM tally WHERE id = :t", {"t": notes["tally_id"]})
        run = one(c, "SELECT status, stats FROM seizure_check_run WHERE id = :r", {"r": started["run_id"]})
    assert got["status"] == "FOUND" and got["undated"] and got["memo_date_not_stated"]
    assert got["documents"][0]["page"] == target_page and got["documents"][0]["verified"].startswith("undated: matched on")
    assert got["search"]["pages_read"] and got["search"]["looked_for"]["numbers"]  # R6 / gap g: the search record is kept
    assert line["status"] == "MATCHED" and line["pass_no"] == 5 and line["confirmed_by"] is None and "R1-R9" in line["matched_on"]
    assert run["status"] == "done" and run["stats"]["found"] >= 1

    # the next ordinary tally keeps what the check proved
    with unit_of_work("system:tally") as c:
        s11_tally.run(c, case_id)
        assert one(c, "SELECT status FROM tally WHERE id = :t", {"t": notes["tally_id"]})["status"] == "MATCHED"
        assert one(c, "SELECT count(*) AS n FROM tally_reference WHERE tally_id = :t AND pass_no = 5", {"t": notes["tally_id"]})["n"] == 1
        rep = seizure_check.report(c, case_id)
    item = next(i for i in rep["items"] if i["seized_item_id"] == notes["id"])
    assert item["position"] == "FOUND" and item["found_by"] == "the rules check"
    assert item["times_checked"] == 1 and item["history"][0]["status"] == "FOUND"                 # how many times it was searched
    assert next(m for m in rep["memos"] if m["seizure_id"] == item["seizure_id"])["times_checked"] == 1 and rep["totals"]["checks_run"] == 1
    assert rep["totals"]["items"] == len(rep["items"]) and sum(m["items"] for m in rep["memos"]) == len(rep["items"])
    assert any(f["seized_item_id"] == notes["id"] for f in rep["found_without_date"])
    assert all(i["position"] in seizure_check.POSITIONS for i in rep["items"])
    assert {x["seized_item_id"] for x in rep["next_steps"]["request_from_court"]} == {i["seized_item_id"] for i in rep["items"] if i["position"] in ("NOT_FOUND", "MENTION_ONLY")}

    # one memo at a time: nothing left to check in it once all its articles are found
    with unit_of_work("reviewer1") as c:
        memo = one(c, "SELECT seizure_id FROM seized_item WHERE id = :s", {"s": notes["id"]})["seizure_id"]
        left = seizure_check.to_check(c, case_id, memo)
        if left:
            assert seizure_check.start(c, REVIEWER, case_id, memo, method="rules_search")["articles"] == left
        else:
            with pytest.raises(Refused, match="Nothing is left"):
                seizure_check.start(c, REVIEWER, case_id, memo)


def test_deleting_a_file_takes_away_the_checks_that_cite_it(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    case_id = case["id"]
    book = upload(case_id, synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("t") as c:
        cs = one(c, "SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b", {"b": book["id"]})["charge_sheet_id"]
    supp = upload(case_id, EXTRA, kind="supplementary", received_on=date(2003, 5, 2), for_charge_sheet_id=cs)
    runner.run_pending()
    with unit_of_work("t") as c:
        item = chk.targets(c, case_id, None)[0]
        run = one(c, "INSERT INTO seizure_check_run (case_id, started_by, status) VALUES (:c, 'reviewer1', 'done') RETURNING id", {"c": case_id})
        execute(c, """INSERT INTO seizure_check (run_id, seized_item_id, status, near_misses, created_by)
                      VALUES (:r, :s, 'NOT_FOUND', CAST(:n AS jsonb), 'llm:claude-test-double')""",
                {"r": run["id"], "s": item["id"], "n": f'[{{"book_id": {supp["id"]}, "page": 1, "reason": "dated otherwise"}}]'})
    from app.core.security import User
    from app.services import purge

    admin = User(1, "reviewer1", "Test Reviewer", "administrator")
    with unit_of_work("reviewer1") as c:
        row = one(c, "SELECT * FROM book WHERE id = :b", {"b": supp["id"]})
        purge.delete_book(c, admin, row, row["file_name"])
        assert one(c, "SELECT count(*) AS n FROM seizure_check WHERE run_id = :r", {"r": run["id"]})["n"] == 0


def test_a_memo_given_a_second_label_is_still_one_memo(case: dict[str, Any]) -> None:  # noqa: F811
    """Nagpur book 4 (8 December 2026): pages 161-165 carry a search panchnama's label running on from p. 155 and the
    seizure panchnama's own label; a later reading took the first, did not find the memo stored under the second, and
    stored memo 7 again as "7 (file p. 161)". SYNTHETIC papers here."""
    from app.pipeline import s9_seizure

    case_id = case["id"]
    book = upload(case_id, synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("t") as c:
        memo = one(c, "SELECT sz.id, sz.memo_no, sz.start_page, sp.charge_sheet_id FROM seizure sz JOIN segment_span sp ON sp.id = sz.span_id WHERE sz.book_id = :b",
                   {"b": book["id"]})
        n_items = one(c, "SELECT count(*) AS n FROM seized_item WHERE seizure_id = :s", {"s": memo["id"]})["n"]
        run = one(c, "INSERT INTO seizure_check_run (case_id, seizure_id, started_by, status) VALUES (:c, :s, 'reviewer1', 'done') RETURNING id",
                  {"c": case_id, "s": memo["id"]})
        # a second label that begins before the memo and runs over its first page (a search panchnama)
        execute(c, """INSERT INTO segment_span (charge_sheet_id, book_id, code, start_page, end_page, suggested_by, rule_name, score)
                      VALUES (:cs, :b, 'M22', :p0, :p1, 'rule:cue:search panchnama', 'cue', 0.6)""",
                {"cs": memo["charge_sheet_id"], "b": book["id"], "p0": memo["start_page"] - 1, "p1": memo["start_page"]})
    with unit_of_work("system:seizure") as c:
        s9_seizure.run(c, book["id"])
        memos = rows(c, "SELECT id, memo_no FROM seizure WHERE book_id = :b AND coalesce(start_page, page_ref) = :p", {"b": book["id"], "p": memo["start_page"]})
        assert [m["memo_no"] for m in memos] == [memo["memo_no"]]                  # one memo, under its own number
        assert one(c, "SELECT count(*) AS n FROM seized_item WHERE seizure_id = :s", {"s": memos[0]["id"]})["n"] == n_items
        assert one(c, "SELECT seizure_id FROM seizure_check_run WHERE id = :r", {"r": run["id"]})["seizure_id"] == memos[0]["id"]


def test_a_person_accepts_or_sets_aside_a_near_miss(case: dict[str, Any]) -> None:  # noqa: F811
    """Every near miss is listed for a person, who may accept it (the article is found, in their name) or set it aside."""
    case_id = case["id"]
    book = upload(case_id, synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("t") as c:
        cs = one(c, "SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b", {"b": book["id"]})["charge_sheet_id"]
    supp = upload(case_id, EXTRA, kind="supplementary", received_on=date(2003, 5, 2), for_charge_sheet_id=cs)
    runner.run_pending()
    with unit_of_work("t") as c:
        item = chk.targets(c, case_id, None)[0]                                   # an article the tally has not found
        run = one(c, "INSERT INTO seizure_check_run (case_id, started_by, status) VALUES (:c, 'reviewer1', 'done') RETURNING id", {"c": case_id})
        near = [{"book_id": supp["id"], "page": 2, "file_name": "synthetic.pdf", "place": "supplementary", "quote": "Copy of Contract Note No. 7453",
                 "date_as_written": "", "reason": "an undated paper needs a hard key AND one more agreeing field"},
                {"book_id": supp["id"], "page": 1, "file_name": "synthetic.pdf", "place": "supplementary", "quote": "Letter dated 02/05/2003",
                 "date_as_written": "02/05/2003", "reason": "the document is dated 02/05/2003"}]
        chk_row = one(c, """INSERT INTO seizure_check (run_id, seized_item_id, status, near_misses, created_by)
                            VALUES (:r, :s, 'NEEDS_PERSON', CAST(:n AS jsonb), 'llm:claude-test-double') RETURNING id""",
                      {"r": run["id"], "s": item["id"], "n": __import__("json").dumps(near)})
        listed = seizure_check.near_misses(c, case_id)
    assert listed["totals"]["to_decide"] == 2 and [x["page"] for x in listed["near_misses"]] == [2, 1]
    with unit_of_work("reviewer1") as c:
        out = seizure_check.decide_near_miss(c, REVIEWER, case_id, chk_row["id"], 1, False, "a covering letter, not the notes")
        assert out["result"] == "set_aside"
        seizure_check.decide_near_miss(c, REVIEWER, case_id, chk_row["id"], 0, True, "checked the page: the contract notes themselves")
        with pytest.raises(Refused, match="already accepted"):
            seizure_check.decide_near_miss(c, REVIEWER, case_id, chk_row["id"], 0, True, None)
        line = one(c, "SELECT status, pass_no, confirmed_by, matched_on FROM tally WHERE seized_item_id = :s", {"s": item["id"]})
        ref = one(c, """SELECT hi.book_id, hi.page_start, tr.result FROM tally_reference tr JOIN tally t ON t.id = tr.tally_id
                        JOIN handover_item hi ON hi.id = tr.handover_item_id WHERE t.seized_item_id = :s AND tr.pass_no = 5""", {"s": item["id"]})
        after = seizure_check.near_misses(c, case_id)
    assert line["status"] == "MATCHED" and line["confirmed_by"] == "reviewer1" and "accepted by reviewer1" in line["matched_on"]
    assert (ref["book_id"], ref["page_start"], ref["result"]) == (supp["id"], 2, "MATCHED")
    assert after["totals"] == {**after["totals"], "to_decide": 0, "accepted": 1, "set_aside": 1}
    assert after["near_misses"][1]["decision"]["note"] == "a covering letter, not the notes"


def test_the_full_read_reads_every_page_and_counts_only_what_the_words_on_the_page_prove(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """D-45: Claude reads every page (in parts) for each memo, lists the places, then reads each article again by rules
    R1-R9. ALIP's own search and key checks take no part; only proof is checked: the quoted words on the cited page.
    The model here is a SCRIPTED stand-in; the papers are SYNTHETIC."""
    case_id = case["id"]
    book = upload(case_id, synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("t") as c:
        cs = one(c, "SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b", {"b": book["id"]})["charge_sheet_id"]
    supp = upload(case_id, synth.SUPPLEMENTARY_PAGES + EXTRA, kind="supplementary", received_on=date(2003, 5, 2), for_charge_sheet_id=cs)
    runner.run_pending()
    with unit_of_work("t") as c:
        cd = one(c, "SELECT si.id, t.id AS tally_id FROM seized_item si JOIN tally t ON t.seized_item_id = si.id WHERE si.description LIKE '%CD%'")
        letter = one(c, "SELECT p.file_page FROM page p JOIN page_ocr o ON o.page_id = p.id WHERE p.book_id = :b AND o.text LIKE '%CD marked ALIP-B%' LIMIT 1",
                     {"b": supp["id"]})["file_page"]
        targets_before = len(chk.targets(c, case_id, None))
        est = seizure_check.full_read_estimate(c, case_id, None)
    assert est["parts"] >= 1 and est["articles"] == targets_before and est["usd_high"] >= est["usd_low"]

    seen: dict[str, Any] = {"readings": 0, "parts_text": ""}

    def locate(content: list[dict[str, Any]], schema: dict[str, Any], **kw: Any) -> llm.LLMResult:
        assert schema is chk.LOCATE_SCHEMA and kw["effort"] == "high"
        seen["readings"] += 1
        text = "\n".join(b["text"] for b in content) + (kw.get("stable") or "")
        seen["parts_text"] += text
        tag = next(line.split(":")[0] for line in text.splitlines() if line.startswith("A") and "CD" in line)
        return llm.LLMResult({"articles": [{"tag": tag, "places": [
            {"book": supp["id"], "page": letter, "last_page": letter, "kind": "document", "quote": "We return the CD marked ALIP-B",
             "date_as_written": "02/05/2003", "note": "the bank returns a CD"},
            {"book": supp["id"], "page": letter, "last_page": letter, "kind": "mention", "quote": "words that are on no page", "date_as_written": "", "note": "x"}]}]},
            "claude-test-double", 1000, 100, "end_turn")

    second: list[dict[str, Any]] = []

    def read_again(calls: list[dict[str, Any]], on_wait: Any = None) -> list[llm.LLMResult]:
        second.extend(calls)
        return [llm.LLMResult({"status": "FOUND", "ocr_uncertain": False, "searched_for": ["CD"], "reason": "the letter returns the CD", "mentions": [],
                               "near_misses": [], "documents": [{"book": supp["id"], "page": letter, "last_page": letter, "quote": "We return the CD marked ALIP-B",
                                                                 "date_as_written": "02/05/2003", "undated": False, "matched_fields": ["description"], "form": "original"}]},
                              "claude-test-double", 500, 50, "end_turn") for _ in calls]

    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "model_name", lambda: "claude-test-double")
    monkeypatch.setattr(llm, "complete_json", locate)
    monkeypatch.setattr(llm, "complete_many", read_again)
    with unit_of_work("reviewer1") as c:
        started = seizure_check.start(c, REVIEWER, case_id, None, method="full_read")
        assert started["method"] == "full_read"
    assert dict(runner.run_pending())[started["job_id"]] == "done"
    # every page of the case was read (the memo's own page left out), and only one article went to the second reading
    assert "Original Cheque No. 984100" in seen["parts_text"] and "Statement of Witness One" in seen["parts_text"]
    assert len(second) == 1 and "found these places" in second[0]["content"][0]["text"]
    with unit_of_work("t") as c:
        got = one(c, "SELECT status, documents, search FROM seizure_check WHERE seized_item_id = :s", {"s": cd["id"]})
        line = one(c, "SELECT status, pass_no FROM tally WHERE id = :t", {"t": cd["tally_id"]})
        others = rows(c, "SELECT status, reason, search FROM seizure_check WHERE seized_item_id <> :s", {"s": cd["id"]})
        run = one(c, "SELECT method, stats FROM seizure_check_run WHERE id = :r", {"r": started["run_id"]})
        calls = one(c, "SELECT count(*) AS n FROM llm_call WHERE purpose = 'seizure_locate'")["n"]
    # the model's FOUND stands although ALIP's key rules would have found no number on the letter: only the words are checked
    assert got["status"] == "FOUND" and "words verified on the page" in got["documents"][0]["verified"]
    # the place whose words are not exactly on the page is kept for the second reading (never a silent miss), marked so
    assert got["search"]["method"] == "full_read" and sorted(p["words_exact"] for p in got["search"]["places_found"]) == [False, True]
    assert line["status"] == "MATCHED" and line["pass_no"] == 5
    assert len(others) == targets_before - 1                                       # every other open article was checked too
    assert all(o["status"] == "NOT_FOUND" and "read every page of the case" in o["reason"] for o in others)
    assert run["method"] == "full_read" and run["stats"]["places_words_not_exact_on_page"] == 1 and calls == seen["readings"]


def test_the_selected_articles_export_as_csv_and_pdf(case: dict[str, Any]) -> None:  # noqa: F811
    """The tally as selected on the screen, to download and keep: only the articles sent, in their order, from the record."""
    from app.services import tally_export

    case_id = case["id"]
    book = upload(case_id, synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("t") as c:
        cs = one(c, "SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b", {"b": book["id"]})["charge_sheet_id"]
    upload(case_id, synth.SUPPLEMENTARY_PAGES, kind="supplementary", received_on=date(2003, 5, 2), for_charge_sheet_id=cs)
    runner.run_pending()
    with unit_of_work("t") as c:
        all_ids = [r["id"] for r in rows(c, "SELECT si.id FROM seized_item si ORDER BY si.id DESC")]
        found = [r["id"] for r in rows(c, "SELECT seized_item_id AS id FROM tally WHERE status = 'MATCHED' AND seized_item_id IS NOT NULL")]
        lines = tally_export.gather(c, case_id, all_ids)
        only_found = tally_export.gather(c, case_id, found)
        pdf = tally_export.to_pdf(c, case_id, lines, "Found · memo PN-1")
    assert [ln["Item"] for ln in lines] and len(lines) == len(all_ids)
    assert {ln["Position"] for ln in only_found} == {"Found"} and len(only_found) == len(found) >= 1
    assert all(ln["Listed at"].startswith("synthetic.pdf, p.") for ln in lines)
    text = tally_export.to_csv(lines).decode("utf-8-sig")
    assert text.splitlines()[0].startswith("Memo,Memo date,Item,Written in the seizure memo") and len(text.splitlines()) >= len(lines) + 1
    assert pdf.startswith(b"%PDF")
    import pymupdf

    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        words = "".join(p.get_text() for p in doc)
    assert "Selection: Found · memo PN-1" in words.replace("\n", " ") and "Cheque No. 984100" in words


def test_the_full_read_never_lets_an_article_pass_unread(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """A memo's articles go in small groups; an answer cut off for length is asked again in halves; an article the answer
    leaves out was not looked for, so it waits for a person instead of being called not found. SCRIPTED model."""
    from app import config

    monkeypatch.setenv("ALIP_CHECK_ARTICLES_PER_READING", "2")
    config.get_settings.cache_clear()
    case_id = case["id"]
    upload(case_id, synth.BUNDLE_PAGES)
    runner.run_pending()
    with unit_of_work("t") as c:
        open_items = chk.targets(c, case_id, None)
    assert len(open_items) >= 2
    left_out = open_items[-1]["id"]
    asked: list[int] = []

    def locate(content: list[dict[str, Any]], schema: dict[str, Any], **kw: Any) -> llm.LLMResult:
        memo_text = content[-1]["text"]
        tags = [line.split(":")[0] for line in memo_text.splitlines() if line.startswith("A")]
        asked.append(len(tags))
        assert len(tags) <= 2                                                 # never more than one group's articles
        if len(tags) == 2 and asked.count(2) == 1:
            return llm.LLMResult(None, "claude-test-double", 10, 64000, "max_tokens", error="cut off")
        ids = [a["id"] for a in open_items]
        answer = [{"tag": t, "places": []} for t in tags
                  if not any(f"item {a['item_no_as_written']}:" in line and a["id"] == left_out for a in open_items for line in memo_text.splitlines() if line.startswith(t + ":"))]
        assert ids
        return llm.LLMResult({"articles": answer}, "claude-test-double", 1000, 10, "end_turn")

    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "model_name", lambda: "claude-test-double")
    monkeypatch.setattr(llm, "complete_json", locate)
    monkeypatch.setattr(llm, "complete_many", lambda calls, on_wait=None: [])
    with unit_of_work("reviewer1") as c:
        started = seizure_check.start(c, REVIEWER, case_id, None, method="full_read")
    assert dict(runner.run_pending())[started["job_id"]] == "done"
    assert 1 in asked and 2 in asked                                           # the cut-off pair was asked again one by one
    with unit_of_work("t") as c:
        res = {r["seized_item_id"]: r for r in rows(c, "SELECT seized_item_id, status, reason FROM seizure_check")}
    assert res[left_out]["status"] == "NEEDS_PERSON" and "could not be read" in res[left_out]["reason"]
    assert all(r["status"] == "NOT_FOUND" for sid, r in res.items() if sid != left_out)
