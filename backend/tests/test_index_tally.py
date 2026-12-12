"""The index tally: each row of the index looked for in what was read. SYNTHETIC rows and names."""

from __future__ import annotations

from datetime import date

from app.pipeline.s4b_index_tally import classify_row, find_row, same_person

MEMOS = [{"memo_no": "7", "book_id": 1, "start_page": 161, "end_page": 165}]
STATEMENTS = [{"person": "Kusum Gajanan Sampleton", "on": date(2002, 5, 7), "book_id": 2, "page": 311, "page_end": 313},
              {"person": "B. V. Aswarson", "on": date(2002, 5, 1), "book_id": 2, "page": 320, "page_end": 321}]
ARRESTS = [{"person": "Alpha Synthetic", "on": date(2002, 5, 3), "book_id": 1, "page": 60, "page_end": None}]
DOCS = [{"title": "Letter to the Manager, Sample Bank, about the account of Alpha Synthetic", "on": date(2002, 4, 16), "book_id": 1, "page": 90, "page_end": 90}]


def row(particulars: str, written: str | None = None) -> dict[str, object]:
    return {"particulars": particulars, "doc_date_as_written": written}


def test_what_kind_of_row_it_is() -> None:
    assert classify_row("Seizure Memo No. [7]") == ("memo", "7") and classify_row("Office Search Panchnama No. 10") == ("memo", "10")
    assert classify_row("Alpha Synthetic, Arrest Form.") == ("arrest", "Alpha Synthetic")
    assert classify_row("Statement of Vijaykumar Himmatlal Sample") == ("statement", "Vijaykumar Himmatlal Sample")
    assert classify_row("Statement given by Anil Sample to the Dy. Supdt. of Police, C.I.D., Nagpur") == ("statement", "Anil Sample")
    assert classify_row("Sau. Kusum Gajanan Sampleton") == ("statement", "Sau. Kusum Gajanan Sampleton")      # the list of statements gives names alone
    assert classify_row("Letter to P.I., Juhu P. Stn., Mumbai.")[0] == "document" and classify_row("Carbon copies of the inspection report")[0] == "document"


def test_one_person_under_two_spellings_and_two_persons_of_one_family() -> None:
    assert same_person("Sau. Kusum Gajanan Sampleton", "Kusum Gajanan Sampleton") and same_person("Bhaurao Vishwanath Aswarson", "B. V. Aswarson")
    assert same_person("Natthuji Govindrao Awarison", "Nathuji Govindrao Awarison")
    assert not same_person("Sunil Sampleton", "Anil Sampleton") and not same_person("Sampleton", "Kusum Sampleton") and not same_person("Alpha One", "Alpha Two")


def test_each_row_is_found_on_its_own_ground_or_said_not_found() -> None:
    got = find_row(row("Seizure Memo No. [7]", "7.5.2002"), MEMOS, STATEMENTS, ARRESTS, DOCS)
    assert (got["result"], got["book_id"], got["page"], got["page_end"]) == ("FOUND", 1, 161, 165) and "same number (7)" in got["how"]
    assert find_row(row("Seizure Memo No. 12"), MEMOS, STATEMENTS, ARRESTS, DOCS)["result"] == "NOT_FOUND"
    got = find_row(row("Sau. Kusum Gajanan Sampleton", "7.5.2002"), MEMOS, STATEMENTS, ARRESTS, DOCS)
    assert (got["result"], got["page"]) == ("FOUND", 311) and "same date" in got["how"]
    got = find_row(row("Statement of Bhaurao Vishwanath Aswarson", "24.5.2002"), MEMOS, STATEMENTS, ARRESTS, DOCS)       # the date differs: proposed
    assert got["result"] == "PROBABLE" and "01/05/2002" in got["how"]
    assert find_row(row("Hiren Nandubhai Samplewala", "28.7.2002"), MEMOS, STATEMENTS, ARRESTS, DOCS)["result"] == "NOT_FOUND"
    assert find_row(row("Alpha Synthetic, Arrest Form.", "3.5.2002"), MEMOS, STATEMENTS, ARRESTS, DOCS)["result"] == "FOUND"
    got = find_row(row("Letter to the Manager, Sample Bank", "16.4.2002"), MEMOS, STATEMENTS, ARRESTS, DOCS)
    assert got["result"] == "PROBABLE" and got["page"] == 90                                        # a likeness is never more than proposed
    assert find_row(row("Letter to the Manager, Sample Bank", "17.4.2002"), MEMOS, STATEMENTS, ARRESTS, DOCS)["result"] == "NOT_FOUND"
