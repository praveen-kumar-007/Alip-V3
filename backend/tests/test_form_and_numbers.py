"""D-50: the court's case number is never a charge sheet number; a page that only continues is one paper with the page
before it; the accused and the witnesses stored are those of the form. All papers are SYNTHETIC."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from app.db.session import execute, one, rows, unit_of_work
from app.pipeline import runner, s8d_form_lists
from app.pipeline import s5b_charge_sheets as s5b
from app.pipeline.s7c_join_pages import continues, label, maker, same_name
from app.pipeline.s8_extract import header_value_ok
from app.services import charge_sheets, master
from tests.test_charge_sheets_auto import Model, sheet, v
from tests.test_pipeline_e2e import case, upload  # noqa: F401  (case is a fixture)
from tests.test_six_charge_sheets import FILES, FIR, B, K, M, S, put

TYPED = "TYPED COPY - CORRECTED\nPage {} of 267 [Handwritten: 12]\n"


def test_which_pages_only_continue() -> None:
    def p(n: int, body: str) -> str:
        return TYPED.format(n) + body

    lst = p(1, "List of witnesses\n36. B. Synth, trustee\n37. F. Synth, C/602, Ravalpada East, Mumbai 4001")
    assert continues(lst, p(2, "38. S. Synthkothari, Trustee\n7. Received Muddamal")) == "its list goes on with number 38"
    assert continues(lst, p(2, "1. S. Synthkothari, Trustee")) is None                                              # a new list
    assert continues(p(1, "10. F.I.R.\n12. Accused:\n(2) Sent up: N. Synth\n(3) not arrested\n1. K. Synth"), p(2, "2. S. Synth")) is not None
    assert continues(p(1, "the accused was detained on 4/1/03 at\n12:00 and produced before the Hon'ble Judicial Magistrate First"), p(2, "Class, and obtained police remand")) is not None
    assert continues(p(1, "the accused"), p(2, "and the bank were told")) == "it begins in the middle of a sentence"
    assert continues(p(1, "in the case."), p(2, "Sd/-\nPolice Inspector")) is not None
    for begins in ("To,\nThe Police Inspector", "Date: 18/8/2002\nMy name is K. Synth", "PANCHNAMA\n1. A. Synth", "SEIZURE PANCHNAMA No. PN-1 dated 13/09/2002", "SAMPLE CO-OPERATIVE BANK LTD.", "Outward No. 12/2003", "FINAL REPORT", "IN THE COURT OF THE SESSIONS JUDGE"):
        assert continues(p(1, "the sentence that runs right to the very edge of this page and then goes on and"), p(2, begins)) is None, begins
    index = p(1, "Index\n33 Letter 1\n34 Panchnama 2")
    assert continues(index, p(2, "35 Remand application 1"), "M09") and continues(index, p(2, "related papers\n35 Remand application 1"), "M09")
    assert label("X99", "M19") == "M19" and label("M14", "M17") == "M17" and label("M02", "M25") == "M02" and label("M09", "M19") == "M09"


def test_the_maker_of_a_statement_and_one_name_in_two_spellings() -> None:
    assert maker(TYPED.format(3) + "Date: 19/10/2003\nMy name is Nand kishore Synthlal Synthtrivedi, Age: 37") == "Nand kishore Synthlal Synthtrivedi"
    assert same_name("Nandkishore Synthlal Synthtrivedi", "Nand Kishore Synthlal Synthtrivedi") and same_name("Ketan R. Synthmaskariya", "Ketan Ramesh Synthmashkariya")
    assert not same_name("Smt. Kruti Niraj Synthsurti", "Niraj Synthsurti") and not same_name("Dhananjay H. Synthagarwal", "Sanjay H. Synthagarwal")


def test_a_police_station_is_a_name_not_the_rest_of_a_sentence() -> None:
    assert header_value_ok("ps_name", "Sample City") and header_value_ok("court", "anything at all")
    for bad in ("currently retired", "1/3 approx In between distance", "Sample city. Case F.I.R. No. I-119/02 of I. P. C 406", "s. During this period, the", "Level)"):
        assert not header_value_ok("ps_name", bad), bad


PAGES = {1: "Charge Sheet Form\nCharge Sheet No. 146/01\n11/11/2002\nFIR No. I-119/2002", 2: "He filed charge sheet number 146/02 on 11/11/2002; its court case number is CC 2121/02 dated 12/11/2002.",
         3: "Charge Sheet No. 146/02 was filed, C.C. No. 2121/02.", 4: "against him Charge sheet No. 2121/02, 1218/03 was filed in the court",
         5: "Final report dated 25/03/2006, court case number 876/06"}


def test_the_courts_number_and_the_wrong_year() -> None:
    texts = {9: PAGES}
    uses = s5b.number_uses(texts)
    assert s5b.is_court_no("2121/2002", uses) and not s5b.is_court_no("146/2002", uses) and not s5b.is_court_no("1/2002", uses)
    first = {**sheet([(9, 1, 4)], number=v("146/01", 9, 1, "Charge Sheet No. 146/01"), when=v("11/11/2002", 9, 1, "11/11/2002"), kind="charge_sheet"), "court_case": v("2121/02", 9, 2, "CC 2121/02")}
    later = sheet([(9, 5, 5)], number=v("876/06", 9, 5, "court case number 876/06"), when=v("25/03/2006", 9, 5, "Final report dated 25/03/2006"), kind="court_case")
    got, _out, notes = s5b.settle({"charge_sheets": [first, later], "outside": [], "doubts": []}, {9: 5}, texts, set())
    assert [(s5b.label_of(s), s["court_case_no"]) for s in got] == [("CS 146/02", "2121/02"), ("CS of 25-03-2006 (no number on the paper)", "876/06")]
    assert any("146/01" in n for n in notes) and any("876/06" in n for n in notes)
    # a charge sheet called by the court's number by mistake, and a year no other paper gives: never a number of our own
    wrong = sheet([(9, 1, 5)], number=v("2121/02", 9, 4, "Charge sheet No. 2121/02"), when=v("11/11/2002", 9, 1, "11/11/2002"), kind="charge_sheet")
    alone = sheet([(9, 1, 5)], number=v("146/01", 9, 1, "Charge Sheet No. 146/01"), when=v("25/03/2006", 9, 5, "dated 25/03/2006"), kind="charge_sheet")
    for cs, name in ((wrong, "CS of 11-11-2002 (no number on the paper)"), (alone, "CS 146/01")):
        assert s5b.label_of(s5b.settle({"charge_sheets": [cs], "outside": [], "doubts": []}, {9: 5}, texts, set())[0][0]) == name


def test_an_empty_main_charge_sheet_held_by_an_empty_supplementary_one_goes_too(case: dict[str, Any]) -> None:  # noqa: F811
    with unit_of_work("t") as c:
        fir = one(c, "INSERT INTO fir (case_id, fir_no, created_by) VALUES (:c, '[not stated]', 't') RETURNING id", {"c": case["id"]})["id"]
        a = one(c, "INSERT INTO charge_sheet (fir_id, label, report_type, chain_seq, suggested_by) VALUES (:f, 'CS 2121/02', 'original', 1, 'rule:x') RETURNING id", {"f": fir})["id"]
        b = one(c, "INSERT INTO charge_sheet (fir_id, label, report_type, supplements_id, chain_seq, suggested_by) VALUES (:f, 'CS 9/03', 'supplementary', :a, 2, 'rule:x') RETURNING id", {"f": fir, "a": a})["id"]
        assert sorted(charge_sheets.drop_empty(c, [a, b])) == ["CS 2121/02", "CS 9/03"]
        assert rows(c, "SELECT id FROM fir WHERE id = :f", {"f": fir}) == []


def test_the_accused_and_the_witnesses_are_those_of_the_form(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """The form is right, but what was read from it is not: an absconding accused "sent up", the one sent up missing, the
    last witness lost."""
    ids: dict[str, int] = {}

    def answer(_n: int) -> dict[str, Any]:
        return {"charge_sheets": [sheet([(ids["B5"], 1, 5)], number=v("146/01", ids["B5"], 1, "Charge Sheet No. 146/01"), when=v("11/11/2002", ids["B5"], 1, "Date: 11/11/2002"),
                                        fir=v(FIR, ids["B5"], 1, f"FIR No. {FIR}"), kind="charge_sheet", sent=[K, S])], "outside": [], "doubts": []}

    Model(monkeypatch, answer)
    ids["B5"] = put(case["id"], "B5", None)
    runner.run_pending()
    with unit_of_work("t") as c:
        assert one(c, "SELECT count(*) AS n FROM charge_sheet_accused WHERE list = 'SENT_UP'")["n"] == 2
        execute(c, "DELETE FROM charge_sheet_accused WHERE name = :n", {"n": S})
        execute(c, "UPDATE charge_sheet_accused SET list = 'SENT_UP', reason = NULL WHERE name IN (:b, :m)", {"b": B, "m": M})
        execute(c, "DELETE FROM charge_sheet_witness WHERE lw_no = '2'")
        stats = s8d_form_lists.run(c, ids["B5"]).stats
        assert (stats["accused_put_right"], stats["accused_added"], stats["witnesses_added"]) == (2, 1, 1)
        got = {r["name"]: (r["list"], r["reason"] is not None) for r in rows(c, "SELECT name, list, reason FROM charge_sheet_accused")}
        assert got[K] == got[S] == ("SENT_UP", False) and got[B] == got[M] == ("NOT_SENT_UP", True)
        assert [r["lw_no"] for r in rows(c, "SELECT lw_no FROM charge_sheet_witness ORDER BY lw_no")] == ["1", "2"]
        assert s8d_form_lists.run(c, ids["B5"]).stats["witnesses_added"] == 0                                         # a second run adds nothing
        board = {r["code"]: r["status"] for r in rows(c, "SELECT code, status FROM segment_status")}
        assert all(board.get(code) == "PRESENT" for code in ("M02", "M04", "M05", "M06", "M08"))
        assert master.sheets(c, case["id"])[0]["charge_sheets"][0]["court_case_no"] is None


def test_the_line_after_the_list_is_never_a_witness() -> None:
    lines = s8d_form_lists.numbered_lines([(1, "44. P. Synth, inspector"), (2, "45. L. Synth, sub inspector, District\nHighway\n7. Received Muddamal: receipt No.\n1. 68/03, date: 25/06/03")])
    assert [x[0] for x in s8d_form_lists.missing_witnesses({43, 44}, {43: 1, 44: 1}, lines)] == [45]
    assert s8d_form_lists.missing_witnesses({43, 44}, {43: 1, 44: 1}, lines)[0][2] == "45. L. Synth, sub inspector, District Highway"
    assert s8d_form_lists.missing_witnesses({1, 3}, {1: 1, 3: 1}, [(2, 1, "2. B. Synth, Officer")]) == [(2, 1, "2. B. Synth, Officer")]
    assert s8d_form_lists.witness_fields("Witness (9) Fatesing Synththakor, residing at Valsad")["name"] == "Fatesing Synththakor"
    assert s8d_form_lists.witness_fields("(1) Punch: D. Synthmodi Residing: Mota Bazar")["role"] == "Punch"
    assert date(2002, 11, 11).year == 2002 and FILES


def test_two_short_forms_a_person_joined_stand_together() -> None:
    from app.domain.names import group

    names = ["S. D. Synthnivasan", "S. D. Synthrinivas", "V. C. Synthshahji", "V. S. Synthshahaj", "Kiran Synthdesai"]
    pair = frozenset(("S. D. Synthnivasan", "S. D. Synthrinivas"))
    without = [sorted(n.written for n in g.names) for g in group(names).groups]
    told = [sorted(n.written for n in g.names) for g in group(names, {pair}).groups]
    assert ["S. D. Synthnivasan"] in without and sorted(pair) in told and len(told) == len(without) - 1


def test_the_letter_i_before_a_number_is_not_a_one() -> None:
    pages = {1: "The charge sheet, numbered 179/03, dated 15/08/03, was filed", 2: "previous charge sheet no. 79/03 Date: 15/08/03", 3: "Supplementary charge sheet I 79/03 dated 15/8/03 was filed",
             4: "Charge sheet No. 110/03 dated 18/11/03", 5: "Charge sheet No. 10/03 of another year", 6: "Charge sheet No. 146/02"}
    uses = s5b.number_uses({1: pages})
    assert s5b.letter_i("179/2003", uses) is not None and s5b.letter_i("179/2003", uses)[0] == "I 79/03"
    assert s5b.letter_i("110/2003", uses) is None and s5b.letter_i("146/2002", uses) is None and s5b.letter_i("79/2003", uses) is None
    got = s5b.settle({"charge_sheets": [sheet([(1, 1, 6)], number=v("179/03", 1, 1, "numbered 179/03"), when=v("15/08/03", 1, 1, "dated 15/08/03"), kind="charge_sheet")], "outside": [], "doubts": []},
                     {1: 6}, {1: pages}, set())[0][0]
    assert (s5b.label_of(got), got["number"]) == ("CS I 79/03", "I 79/03")
    assert s5b.label_of({"number": "I110/03", "date": None, "pieces": []}) == "CS 110/03"
