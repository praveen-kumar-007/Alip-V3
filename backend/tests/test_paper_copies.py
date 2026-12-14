"""One paper, many copies (D-56): a paper filed again with a later charge sheet is a copy of the first, never a second
paper; the status board says COPY_ONLY / NOT_REPEATED and the merged tables show each paper once. All papers are SYNTHETIC."""

from __future__ import annotations

from typing import Any

from app.db.session import execute, one, rows, unit_of_work
from app.pipeline import runner, s9e_paper_copies
from app.pipeline.s7c_join_pages import continues
from app.services import master
from tests.test_master_tables import MAIN, supplementary
from tests.test_pipeline_e2e import case, upload  # noqa: F401  (case is a fixture)

FACTS = [
    "The complainant bank invested its surplus funds in government securities through the synthetic broker firm",
    "The broker firm promised delivery of the securities within three working days of every payment",
    "The bank paid the full price by cheques drawn on its current account at the synthetic district branch",
    "No security was delivered to the bank and no subsidiary general ledger entry was ever made in its favour",
    "When the bank asked for the securities the accused gave assurances in writing and in person",
    "The accused later stopped answering letters and the office of the broker firm was found closed",
    "The bank therefore suffered a loss of the whole amount paid with interest and charges",
    "The papers of every purchase are kept at the head office of the bank and will be produced",
]


def complaint(typed_again: bool = False, maker_date: str = "06/06/2002") -> str:
    """A long synthetic written complaint (about 400 words); `typed_again` changes some words, as a second typist would."""
    body = []
    for i in range(6):
        for n, s in enumerate(FACTS):
            line = f"{i * 8 + n + 1}. {s} in the year of the contract number {7000 + i * 8 + n}."
            if typed_again and n in (0, 2, 5):
                line = line.replace(" the ", " our ").replace("accused", "accused persons").replace("in the year of", "during")
            body.append(line)
    return ("3\nCOMPLAINT\nTo, the Police Inspector, Sample Town Police Station\n"
            f"Date: {maker_date}\nComplainant: Ramesh Synthmehta, Manager, Sample Co-operative Bank\n" + "\n".join(body)
            + f"\nPlace: Sample Town  Date: {maker_date}\nSd/- Ramesh Synthmehta")


def paper(text: str, maker: str | None = None) -> dict[str, Any]:
    return {"words": s9e_paper_copies.words_of([text]), "dates": s9e_paper_copies.dates_of([text]), "maker": maker}


def test_the_same_paper_word_for_word_or_typed_again_is_a_copy() -> None:
    first = paper(complaint())
    assert s9e_paper_copies.decide(first, paper(complaint()))[0] == "copy"
    verdict, likeness, why = s9e_paper_copies.decide(first, paper(complaint(typed_again=True)))
    assert verdict == "copy" and 0.85 <= likeness < 0.97 and "typed again" in why
    fuller = complaint(typed_again=True).replace("Place: Sample Town", "Received on 07/06/2002 and 08/06/2002. Place: Sample Town")
    assert s9e_paper_copies.decide(first, paper(fuller))[0] == "copy"       # a second typing reads two dates more: still the same paper


def test_papers_that_differ_are_never_linked() -> None:
    first = paper(complaint())
    assert s9e_paper_copies.decide(first, paper(complaint(maker_date="09/09/2003")))[0] is None           # other dates
    short_a = "To, the Police Inspector, Udhana Police Station. Please send the certified copy of the FIR. " * 3
    short_b = short_a.replace("Udhana", "Salabatpura")
    assert s9e_paper_copies.decide(paper(short_a), paper(short_b))[0] != "copy"                         # a short letter to another office
    statement = "My name is {0}, age 40, resident of Sample Town. I state that the panchnama was drawn before me. " * 6
    assert s9e_paper_copies.decide(paper(statement.format("Asha Synthrao"), "Asha Synthrao"),
                                   paper(statement.format("Vinod Synthkar"), "Vinod Synthkar"))[0] is None  # two persons' statements


def test_the_fir_translated_again_is_the_same_paper_but_a_court_paper_is_not() -> None:
    fir = ("FIRST INFORMATION REPORT Sample Town Police Station I Cr. R. No. 93/2002 under sections 406, 409, 420, 421, 422, 423, 120B and 34 "
           "registered on 06/06/2002 at 14 hours on the complaint of Ramesh Synthmehta about purchases of 15/05/2001 and 19/03/2002 "
           "for Rs. 2,75,00,000 through account 5501 and contract notes 6573 and 6574. ") * 2
    again = ("Sample Town Police Station, crime register number 93/2002, offence under sections 406, 409, 420, 421, 422, 423, 120B, 34 of the "
             "penal code, entered 06/06/2002 at 14 hours; informant Ramesh Synthmehta states the contracts dated 15/05/2001 and 19/03/2002 "
             "worth Rs. 2,75,00,000 under account 5501, notes 6573 and 6574 were never honoured. ") * 2
    warrant = ("Given under my hand and the seal of the court this 25th day, on 25/09/2002, in Sample Town I Cr. R. No. 93/2002 "
               "under sections 406, 409 and 420 registered on 06/06/2002: the prisoner to be produced on 19/03/2002. ") * 2
    a, b, w = ({**paper(t), "code": "M03"} for t in (fir, again, warrant))
    verdict, likeness, why = s9e_paper_copies.decide(a, b)
    assert verdict == "copy" and likeness >= 0.55 and "other words" in why
    assert s9e_paper_copies.decide(a, w)[0] != "copy"                           # the dates of the one are not all in the other
    assert s9e_paper_copies.decide({**a, "code": "M28"}, {**b, "code": "M28"})[0] != "copy"   # only for the papers of the case itself


def test_the_same_printed_form_with_another_number_is_another_paper() -> None:
    form = ("FORM OF TRANSFER Government Promissory Note Book Debt Certificate No. BY {0} for Rs. 1,00,00,000 of the 11.50 percent loan "
            "transferred by Sample Co-operative Bank to the buyer on 15/05/2001 serial {1} registered at the Public Debt Office Mumbai. ") * 4
    first, second = paper(form.format(1723, 145)), paper(form.format(1724, 146))
    verdict, _r, why = s9e_paper_copies.decide(first, second)
    assert verdict is None and "another number" in why                          # two certificates: never linked, nothing to ask
    assert s9e_paper_copies.decide(first, paper(form.format(1723, 145)))[0] == "copy"
    note = {**paper(form.format(1723, 145) + " dated 02/06/2001 and 07/08/2001"), "code": "M13"}
    other = {**paper(form.format(1724, 146) + " dated 02/06/2001 and 07/08/2001"), "code": "M13"}
    assert s9e_paper_copies.decide(note, other)[0] is None                       # also among the complainant's own papers
    deep = paper(form.format(1723, 145) * 3 + " closing figure 6577")
    assert s9e_paper_copies.decide(deep, paper(form.format(1723, 145) * 3 + " closing figure 6578"))[0] == "maybe"   # a slip deep inside: a person looks


def test_the_first_charge_sheet_holds_the_original() -> None:
    a = {"id": 1, "fir_id": 1, **paper(complaint())}
    b = {"id": 2, "fir_id": 1, **paper(complaint(typed_again=True))}
    c = {"id": 3, "fir_id": 1, **paper(complaint())}
    other_fir = {"id": 4, "fir_id": 2, **paper(complaint())}
    copies, maybe = s9e_paper_copies.link([a, b, c, other_fir])
    assert {k: v[0] for k, v in copies.items()} == {2: 1, 3: 1} and maybe == []       # a copy of another FIR's paper is not linked


def test_a_list_written_with_dashes_goes_on_over_the_page() -> None:
    before = "17. Shri Ketan Synthmaskar\n- Age: 35\n- Occupation: Trade\n18. Shri Niraj Synthsurti\n- Age: 34"
    after = "- Occupation: Trade\n- Address: Surya Flats, Bharuch\nBesides this, all the accused found shall be charged\nComplaint:\nThe complaint is filed"
    assert continues(before, after, "M11") == "the list of the page before goes on"


def test_a_complaint_filed_again_is_a_copy_and_the_board_and_the_merged_table_say_so(case: dict[str, Any]) -> None:  # noqa: F811
    case_id = case["id"]
    upload(case_id, [*MAIN, complaint()])
    runner.run_pending()
    upload(case_id, [*supplementary("33/03", "24/03/2003", ["Gamma Synthetic, aged 35, Broker"], ["Kiran Synthdesai, Manager, Sample Bank"], "IPC 406"),
                     complaint(typed_again=True)])
    upload(case_id, supplementary("12/04", "02/02/2004", ["Delta Synthetic, aged 50, Trader"], ["Kiran Synthdesai, Manager, Sample Bank"], "IPC 406"))
    runner.run_pending()
    with unit_of_work("t") as c:
        sheets = {r["report_no"]: r["id"] for r in rows(c, "SELECT cs.id, cs.report_no FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = :c", {"c": case_id})}
        spans = rows(c, """SELECT s.id, s.charge_sheet_id FROM segment_span s JOIN book b ON b.id = s.book_id WHERE b.case_id = :c AND s.code = 'M11'
                           ORDER BY s.book_id""", {"c": case_id})
        links = rows(c, "SELECT * FROM paper_copy")
        status = {(r["charge_sheet_id"], r["code"]): r for r in rows(c, "SELECT * FROM segment_status WHERE code = 'M11'")}
        papers = master.table(c, case_id, "paper")
    assert [s["charge_sheet_id"] for s in spans] == [sheets["116/02"], sheets["33/03"]]
    m11_ids = {sp["id"] for sp in spans}
    assert [(ln["span_id"], ln["original_span_id"]) for ln in links if ln["span_id"] in m11_ids] == [(spans[1]["id"], spans[0]["id"])]   # nothing deleted
    assert len(links) == 2                                   # and the synthetic bundle's statement repeated on its p. 12 is a copy of p. 10
    assert status[(sheets["116/02"], "M11")]["status"] == "PRESENT"
    assert (status[(sheets["33/03"], "M11")]["status"], status[(sheets["33/03"], "M11")]["other_charge_sheet_id"]) == ("COPY_ONLY", sheets["116/02"])
    assert (status[(sheets["12/04"], "M11")]["status"], status[(sheets["12/04"], "M11")]["other_charge_sheet_id"]) == ("NOT_REPEATED", sheets["116/02"])
    m11 = [ln for ln in papers["lines"] if ln["fields"]["code"] == "M11"]
    assert len(m11) == 1 and m11[0]["named_in"] == 2 and m11[0]["fields"]["copies"] == 1                            # one complaint, its copy beside it
    assert m11[0]["fields"]["original"].startswith("CS 116/02") and m11[0]["fields"]["copies_at"].startswith("CS 33/03")

    # a person's own status is never changed, and running the stage again changes nothing
    with unit_of_work("t") as c:
        execute(c, "UPDATE segment_status SET status = 'MISSING', other_charge_sheet_id = NULL, confirmed_by = 'reviewer1' WHERE charge_sheet_id = :cs AND code = 'M11'",
                {"cs": sheets["12/04"]})
        again = s9e_paper_copies.run_case(c, case_id)
        kept = one(c, "SELECT status FROM segment_status WHERE charge_sheet_id = :cs AND code = 'M11'", {"cs": sheets["12/04"]})
        assert again["copies"] == 2 and kept["status"] == "MISSING"


NOTE = ("CONTRACT NOTE (Regulation 3.5) Subject to the jurisdiction of the courts in India. Contract note issued by members acting for "
        "constituents as brokers and agents. To, THE SAMPLE PEOPLES CO-OPERATIVE BANK LTD, BAZAAR SAMPLETOWN. CONTRACT NO. LBL/NSE/2001 - {0}. "
        "Stamp as required under the Bombay Stamp Act. We have this day done by your order and to your account the following transactions "
        "in government securities of the face value stated, at the price and settlement date stated below.")
BACK = ("This contract is made subject to the Rules, Bye-Laws and Regulations, and usages of the National Stock Exchange of India Limited, "
        "Bombay and other Government or Regulatory bodies as applicable. Brokerage has been charged as stated. This contract is subject to "
        "the jurisdiction of the courts in Bombay and any dispute shall be referred to arbitration in Bombay.")


def test_a_typed_page_note_is_not_a_number_of_the_paper() -> None:
    a = s9e_paper_copies.words_of(["[Page no. 439]\n" + NOTE.format(6407)])
    b = s9e_paper_copies.words_of(["[Page no. 468]\n" + NOTE.format(6407)])
    assert a == b and "439" not in a


def test_one_printed_form_one_label_and_a_persons_label_stays() -> None:
    def p(i: int, code: str, number: int, by: str | None = None) -> dict[str, Any]:
        return {"id": i, "code": code, "book_id": 1, "start_page": i * 2, "end_page": i * 2 + 1, "confirmed_by": by,
                "face": s9e_paper_copies.words_of([NOTE.format(number)])}
    run = [p(1, "M13", 6405), p(2, "M13", 6813), p(3, "M28", 6859), p(4, "M13", 6941)]
    assert s9e_paper_copies.form_runs(run) == {3: "M13"}
    assert s9e_paper_copies.form_runs([*run[:2], p(3, "M28", 6859, by="reviewer1"), run[3]]) == {}           # a person's label stays
    assert s9e_paper_copies.form_runs(run[:3]) == {3: "M13"}
    assert s9e_paper_copies.form_runs([p(1, "M02", 6405), p(2, "M13", 6813), p(3, "M13", 6859)]) == {}         # a charge sheet form is never relabelled


def test_the_printed_back_of_a_note_belongs_to_the_note() -> None:
    from app.pipeline.s7c_join_pages import printed_back

    backs = [(s9e_paper_copies.words_of([NOTE.format(6405)]), s9e_paper_copies.words_of([BACK]))]
    assert printed_back(backs, NOTE.format(6939), BACK) is not None
    assert printed_back(backs, "Statement of a witness recorded under section 161 " * 8, BACK) is None       # another kind of paper before it
    assert printed_back(backs, NOTE.format(6939), NOTE.format(7435)) is None                                 # the face of the next note


def test_copies_take_their_originals_label_before_the_run_decides() -> None:
    """The Gandevi pattern: a first set of notes mostly M13 with one M28; a second set of copies mostly mislabelled M28."""
    def p(i: int, code: str, number: int, page: int) -> dict[str, Any]:
        return {"id": i, "code": code, "book_id": 1, "start_page": page, "end_page": page, "confirmed_by": None,
                "face": s9e_paper_copies.words_of([NOTE.format(number)])}
    first = [p(1, "M13", 6405, 1), p(2, "M13", 6813, 2), p(3, "M13", 6859, 3), p(4, "M28", 7435, 4)]
    second = [p(11, "M28", 6405, 10), p(12, "M28", 6813, 11), p(13, "M28", 6859, 12), p(14, "M13", 7435, 13), p(15, "M28", 9999, 14)]
    out = s9e_paper_copies.labels(first + second, {11: 1, 12: 2, 13: 3, 14: 4})
    assert {i: c for i, (c, _w) in out.items()} == {4: "M13", 11: "M13", 12: "M13", 13: "M13", 15: "M13"}    # all one kind; 14 was right
    assert out[11][1] == "a copy has the label of its original" and out[15][1] == "the same printed form as the papers around it"


def test_the_papers_after_the_complainants_list_are_the_complainants() -> None:
    def p(i: int, code: str, text: str, page: int) -> dict[str, Any]:
        w = s9e_paper_copies.words_of([text])
        return {"id": i, "code": code, "book_id": 1, "start_page": page, "end_page": page, "confirmed_by": None, "face": w, "words": w}
    listing = "In the court of the Judicial Magistrate. The complainant of this case presents the following documentary list: contract notes"
    papers = [p(1, "M13", listing, 10), p(2, "M28", NOTE.format(6505), 11), p(3, "M28", NOTE.format(6407), 12), p(4, "M13", NOTE.format(6403), 13),
              p(5, "M28", NOTE.format(6409), 14), p(6, "X06", "Exhibit 157 in Criminal Case 2778/04 " * 5, 15), p(7, "M28", NOTE.format(7000), 16)]
    assert s9e_paper_copies.complainants_papers(papers) == {2: "M13", 3: "M13", 5: "M13"}       # the run ends at the court paper
    out = s9e_paper_copies.labels(papers, {})
    assert {i: c for i, (c, _w) in out.items()} == {2: "M13", 3: "M13", 5: "M13"}


def test_a_person_joins_a_span_to_the_paper_above_and_deletes_one(case: dict[str, Any]) -> None:  # noqa: F811
    import pytest

    from app.services import review
    from app.services.books import Refused
    from tests.test_pipeline_e2e import REVIEWER

    case_id = case["id"]
    book = upload(case_id, MAIN)
    runner.run_pending()
    with unit_of_work("reviewer1") as c:
        spans = rows(c, "SELECT * FROM segment_span WHERE book_id = :b AND parent_span_id IS NULL ORDER BY start_page", {"b": book["id"]})
        low = next(b for b in spans if any(a["end_page"] == b["start_page"] - 1 and a["id"] != b["id"] for a in spans) and b["region"] == "full")
        up = max((a for a in spans if a["end_page"] == low["start_page"] - 1 and a["id"] != low["id"]), key=lambda a: (a["start_page"], a["id"]))
        joined = review.join_span(c, REVIEWER, case_id, low["id"], "one paper")
        assert (joined["id"], joined["start_page"], joined["end_page"], joined["code"]) == (up["id"], up["start_page"], low["end_page"], up["code"])
        assert joined["confirmed_by"] == REVIEWER.username and one(c, "SELECT 1 AS x FROM segment_span WHERE id = :i", {"i": low["id"]}) is None
        assert one(c, "SELECT count(*) AS n FROM audit_log WHERE action = 'span.join' AND entity_id = :i", {"i": str(up["id"])})["n"] == 1
        first = min(spans, key=lambda s: s["start_page"])
        with pytest.raises(Refused):
            review.join_span(c, REVIEWER, case_id, first["id"])               # nothing above the first paper of a file
        review.reject_span(c, REVIEWER, case_id, joined["id"], "deleted on purpose")
        assert one(c, "SELECT 1 AS x FROM segment_span WHERE id = :i", {"i": joined["id"]}) is None
