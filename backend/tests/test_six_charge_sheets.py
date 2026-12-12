"""One FIR, six charge sheets in six files (D-48). SYNTHETIC papers with the difficulties the user's schema paper lists: a
number left blank, a number typed wrongly, one charge sheet in two files, two in one file, copies of another charge
sheet's pages, the FIR of another case inside a file, the FIR number written in two ways, a witness list that begins at 46."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from app.core import storage
from app.db.session import one, rows, unit_of_work
from app.domain.firs import fir_key, same_fir
from app.pipeline import runner
from app.services import books, charge_sheets, master
from app.services.books import Refused
from tests import synth
from tests.test_pipeline_e2e import REVIEWER, case  # noqa: F401  (case is a fixture)

FIR = "I-119/2002"
K, S, B, M, T, N, G = ("Kiran Synthsheth", "Sanjay Synthagarwal", "Subodh Synthbhandari", "Ketan Synthmaskariya", "Nand Synthtrivedi", "Niraj Synthsurti", "Salil Synthgandhi")
H = "Hiten Synthshah"
W = [f"{n}, Officer" for n in ("Dharmin Synthdesai", "Chetan Synthpatel", "Mukesh Synthnayak", "Anita Synthkanekar", "Rammurti Synthsundar", "Kamlesh Synthjagniya")]


def form(no: str, when: str, sent: list[str], left: list[str], wit: list[str], start: int = 1, fir: str = FIR) -> str:
    lines = ["FINAL REPORT UNDER SECTION 173 CrPC", "Police Station: Sample City", "District: Sampleshire", f"Charge Sheet No. {no}     Date: {when}", f"FIR No. {fir}",
             "Sections: IPC 406, 409, 420", "Accused sent for trial", *[f"{i}. {a}" for i, a in enumerate(sent, 1)],
             "Not sent for judicial proceedings", *[f"{i}. {a}" for i, a in enumerate(left, 1)],
             "List of witnesses", *[f"{i}. {w}" for i, w in enumerate(wit, start)]]
    return "\n".join(lines)


def letters(n: int, about: str) -> list[str]:
    return [f"Letter of the bank about {about}, sheet {i}" for i in range(1, n + 1)]


COPY_2008 = form("______", "05/05/2008", [G], [f"{K}, charged earlier", f"{H}, no evidence found"], [W[5], W[0]])
BLANK = "______"
FILES: dict[str, list[str]] = {
    "B4": ["FORWARDING REPORT\nTo the Judicial Magistrate\nPolice Station: Sample City District: Sampleshire\nCharge Sheet No. 146/02 dated 10/11/2002 in FIR No. " + FIR, *letters(5, "the loans")],
    "B5": [form("146/01", "11/11/2002", [K, S], [f"{B}, absconding", f"{M}, absconding", f"{H}, absconding"], W[:2]), *letters(4, "the bonds")],
    "B6": [form("33/03", "24/03/2003", [B], [f"{K}, charged earlier", f"{M}, absconding"], [W[2], W[0]], fir="I-C.R. No. 119/02"), *letters(4, "the deposits"),
           "FIRST INFORMATION REPORT\nPolice Station: Othertown District: Other\nFIR No. I-274/2002 dated 06/08/2002\nSections 406 IPC", "Second page of the report of the other town"],
    "B1": [form(BLANK, "15/08/2003", [M], [f"{K}, charged earlier", f"{H}, no evidence found"], [W[1], W[0]]), *letters(14, "the certificates"),
           form(BLANK, "25/03/2006", [T], [f"{K}, charged earlier"], W[:4], start=46), *letters(2, "the notes")],
    "B2": [*letters(3, "the arrest"), COPY_2008, *letters(13, "the remand"), form(BLANK, "18/09/2006", [N], [f"{K}, charged earlier"], [W[4], W[0]])],
    "B3": [COPY_2008, *letters(3, "the trial")],
}
P = dict[str, Any]


def piece(name: str, kind: str, when: date | None, first: int | None = None, last: int | None = None) -> P:
    return {"name": name, "kind": kind, "report_date": when, "fir_no": FIR, "start_page": first, "end_page": last}


SAID: dict[str, list[P]] = {
    "B4": [piece("146/02", "original", date(2002, 11, 10))],
    "B5": [piece("146/02", "original", date(2002, 11, 10))],
    "B6": [piece("33/03", "supplementary", date(2003, 3, 24), 1, 5)],                                        # pp. 6-7: another case's FIR, left out
    "B1": [piece("179/03", "supplementary", date(2003, 8, 15), 1, 15), piece("110/03", "supplementary", date(2006, 3, 25), 16, 18)],
    "B2": [piece("110/03", "supplementary", date(2006, 3, 25), 1, 3), piece("CS 2008", "supplementary", date(2008, 5, 5), 4, 4),
           piece("110/03", "supplementary", date(2006, 3, 25), 5, 17), piece("CC 876/06", "supplementary", date(2006, 9, 18), 18, None)],
    "B3": [piece("CS 2008", "supplementary", date(2008, 5, 5))],
}
ORDER = ["CS 146/02", "CS 33/03", "CS 179/03", "CS 110/03", "CC 876/06", "CS 2008"]


def put(case_id: int, name: str, said: list[P] | None) -> int:
    stored = storage.receive_pdf(synth.pdf_stream(FILES[name]))
    with unit_of_work("reviewer1") as c:
        return int(books.create_book(c, REVIEWER, case_id=case_id, kind="chargesheet", stored=stored, file_name=f"{name}.pdf", charge_sheets=said)["id"])


def right(case_id: int) -> None:
    """The six charge sheets as the papers have them: every list whole, under its own charge sheet, with its own numbers."""
    with unit_of_work("t") as c:
        firs = master.sheets(c, case_id)
        acc = {ln["name"]: ln for ln in master.table(c, case_id, "accused")["lines"]}
        wit = {ln["name"]: ln for ln in master.table(c, case_id, "witness")["lines"]}
        stray = rows(c, "SELECT name FROM charge_sheet_accused a JOIN book b ON b.id = a.book_id WHERE b.file_name = 'B6.pdf' AND a.page_ref > 5")
        loose = one(c, """SELECT count(*) AS n FROM segment_span s JOIN charge_sheet_extent e ON e.book_id = s.book_id AND s.start_page BETWEEN e.start_page AND e.end_page
                          WHERE s.charge_sheet_id IS NOT NULL AND s.charge_sheet_id <> e.charge_sheet_id""")["n"]
        outside = rows(c, "SELECT DISTINCT s.code FROM segment_span s JOIN book b ON b.id = s.book_id WHERE b.file_name = 'B6.pdf' AND s.start_page > 5")
    assert [f["fir_no"] for f in firs] == [FIR] and [s["label"] for s in firs[0]["charge_sheets"]] == ORDER                 # one FIR, six, in the order of their dates
    assert [s["report_type"] for s in firs[0]["charge_sheets"]] == ["original"] + ["supplementary"] * 5
    assert stray == [] and loose == 0 and outside == [{"code": "X01"}]                                                # the other case's papers: kept, in no table

    def numbers(ln: dict[str, Any]) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for a in ln["appearances"]:
            out.setdefault(a["label"], [])
            if a["no_in_sheet"] not in out[a["label"]]:
                out[a["label"]].append(a["no_in_sheet"])
        return out

    desai = wit["Dharmin Synthdesai"]
    assert (desai["named_in"], desai["sheets_in_fir"]) == (6, 6)
    assert numbers(desai) == {"CS 146/02": ["1"], "CS 33/03": ["2"], "CS 179/03": ["2"], "CS 110/03": ["46"], "CC 876/06": ["2"], "CS 2008": ["2"]}  # his number in EACH list
    assert numbers(wit["Anita Synthkanekar"]) == {"CS 110/03": ["49"]} and wit["Anita Synthkanekar"]["named_in"] == 1
    assert {n: ln["named_in"] for n, ln in wit.items()} == {"Dharmin Synthdesai": 6, "Chetan Synthpatel": 3, "Mukesh Synthnayak": 2, "Anita Synthkanekar": 1,
                                                            "Rammurti Synthsundar": 1, "Kamlesh Synthjagniya": 1}
    assert {n: ln["fields"]["final_position"] for n, ln in acc.items()} == {
        K: "Charge-sheeted (CS 146/02)", S: "Charge-sheeted (CS 146/02)", B: "Charge-sheeted (CS 33/03)", M: "Charge-sheeted (CS 179/03)", T: "Charge-sheeted (CS 110/03)",
        N: "Charge-sheeted (CC 876/06)", G: "Charge-sheeted (CS 2008)", H: "Not sent up: no evidence"}
    assert acc[K]["named_in"] == 6 and acc[B]["named_in"] == 2


def test_one_fir_number_however_it_is_written() -> None:
    a = fir_key("I-119/2002")
    for same in ("I-C.R. No. 119/02", "I - 119 / 2002", "Crime No. 119/2002", "F.I.R. No. 119/02", "119/2002", "I-CR 119/2002", "૧૧૯/૨૦૦૨"):
        assert same_fir(a, fir_key(same)), same
    for other in ("II-119/2002", "I-274/2002", "I-119/2003", "I-1119/2002"):
        assert not same_fir(a, fir_key(other)), other
    assert fir_key("[not stated]") is None and not same_fir(None, None)


def test_said_at_upload_six_charge_sheets_come_out_right(case: dict[str, Any]) -> None:  # noqa: F811
    for name in ("B4", "B5", "B6", "B1", "B2", "B3"):                                                                 # all queued before anything is read
        put(case["id"], name, SAID[name])
    done = runner.run_pending()
    assert all(s in ("done", "waiting_review") for _j, s in done)
    right(case["id"])
    with unit_of_work("t") as c:
        typed = one(c, "SELECT description FROM issue WHERE kind = 'report_number_variants' AND description LIKE '%146/01%'")
        assert typed and "You named this charge sheet CS 146/02" in typed["description"]                                # the wrong number on the form is noted, not followed
        _t, head, data = master.gather(c, case["id"], "witness", None, None)
    assert head[4:10] == ORDER                                                                                          # a column for each charge sheet
    assert next(r for r in data if r[0] == "Dharmin Synthdesai")[4:10] == ["no. 1, p. 1", "no. 2, p. 1", "no. 2, p. 1", "no. 46, p. 16", "no. 2, p. 18", "no. 2, p. 4"]   # the same page lies in two files: it is read once


def test_corrected_after_the_reading_it_comes_out_the_same_and_nothing_is_read_again(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    ids = {}
    for name in ("B4", "B5", "B6", "B1", "B2", "B3"):
        ids[name] = put(case["id"], name, None)                                                                        # nothing said: the rules do what they can
    runner.run_pending()
    with unit_of_work("t") as c:
        firs = {f["fir_no"] for f in master.sheets(c, case["id"])}
        told = rows(c, "SELECT description FROM issue WHERE kind = 'report_assumed_for_file' AND description LIKE '%another charge sheet%'")
        n = {t: one(c, f"SELECT count(*) AS n FROM {t}")["n"] for t in ("charge_sheet_accused", "charge_sheet_witness", "segment_span", "chunk")}
    assert firs == {FIR}                                                                                                # "I-C.R. No. 119/02" is the same FIR
    assert any("File page 16" in t["description"] for t in told)                                                       # the blank form is pointed out
    with unit_of_work("reviewer1") as c:
        with pytest.raises(AssertionError):
            right(case["id"])
        for name in ("B4", "B5", "B6", "B1", "B2", "B3"):
            charge_sheets.declare(c, REVIEWER, case["id"], ids[name], SAID[name])
    right(case["id"])
    with unit_of_work("t") as c:
        assert n == {t: one(c, f"SELECT count(*) AS n FROM {t}")["n"] for t in n}                                         # every value is still there
        assert runner.run_pending() == []                                                                               # and no job was started


def test_what_is_said_wrongly_is_refused_and_nothing_is_kept(case: dict[str, Any]) -> None:  # noqa: F811
    def refused(name: str, said: list[P], words: str) -> None:
        with pytest.raises(Refused, match=words):
            put(case["id"], name, said)

    main = SAID["B4"][0]
    refused("B6", SAID["B6"], "main charge sheet of FIR I-119/2002 is not in the case yet")
    refused("B4", [{**main, "end_page": 4}, piece("33/03", "supplementary", None, 4, 6)], "Page 4 is given to two charge sheets")
    refused("B4", [{**main, "end_page": 99}], "must run from 1 to 6")
    refused("B4", [{**main, "fir_no": None}], "Give the FIR number")
    with unit_of_work("t") as c:
        assert one(c, "SELECT (SELECT count(*) FROM book) + (SELECT count(*) FROM charge_sheet) + (SELECT count(*) FROM fir) AS n")["n"] == 0
    first = put(case["id"], "B4", SAID["B4"])                                                                            # the same file goes in once it is said rightly
    refused("B5", [piece("33/03", "original", None)], "already has a main charge sheet: CS 146/02")
    runner.run_pending()
    with unit_of_work("reviewer1") as c:
        out = charge_sheets.declare(c, REVIEWER, case["id"], first, [{**main, "start_page": 2, "end_page": 5, "fir_no": None}])                 # the case's one FIR
    assert out["pages_of_no_charge_sheet"] == [(1, 1), (6, 6)]


def test_one_charge_sheet_and_nothing_said_works_as_before(case: dict[str, Any]) -> None:  # noqa: F811
    stored = storage.receive_pdf(synth.pdf_stream(synth.BUNDLE_PAGES))
    with unit_of_work("reviewer1") as c:
        books.create_book(c, REVIEWER, case_id=case["id"], kind="chargesheet", stored=stored, file_name="one.pdf")
    runner.run_pending()
    with unit_of_work("t") as c:
        firs = master.sheets(c, case["id"])
    assert len(firs) == 1 and firs[0]["single"] and firs[0]["charge_sheets"][0]["label"] == "CS 116/02"
