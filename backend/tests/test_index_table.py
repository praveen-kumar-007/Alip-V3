"""The index drawn as a five-column table. The lines are SYNTHETIC, written in the layout of the first real index."""

from __future__ import annotations

from app.pipeline import s4_index

PAGE = """-=: I N D E X :=-
=================
P. Stn. Sample Town Cr. No. 116/2002 Sections 406, 420 I.P.C.
Sr. Description of Paper Date Page No. Nos.
No.
1. 2. 3. 4. 5.
1. Charge-sheet No. 116/02
2. First Information Report No. 116/02 u/s 406, 420 I.P.C. 25.4.2002 1 to 3 3
3. Letter given by Witness One, Special Auditor [Bank], Co- 29.4.2002 9 to 13 5
operative Societies, Sample Town to P. Stn. Sample Town.
4. Seizure Memo No. [7] 7.5.2002 78 to 80 3
5. Office Search Panchnama No. 10 15.5.02 90 1
6. Notices given to the banks as per Section 91 Cr.P.C. 538 to 541 4
7. Statement of Witness Two 22.8.2002 825 to 827 3
Sample Town, Sd/-
[ Sample Officer ]
Date :- 21/11/2002. Dy. Superintendent of Police""".splitlines()


def test_every_row_of_the_table_is_read_with_its_date_range_and_count() -> None:
    got = s4_index.parse_index_lines(PAGE)
    assert [r["serial"] for r in got] == ["1", "2", "3", "4", "5", "6", "7"]
    by = {r["serial"]: r for r in got}
    assert by["1"]["printed_raw"] is None and by["1"]["particulars"] == "Charge-sheet No. 116/02"       # a row with no page
    assert (by["2"]["printed_raw"], by["2"]["printed_to"], by["2"]["pages_stated"], by["2"]["doc_date"]) == ("1", 3, 3, "25.4.2002")
    # a description over two lines is one row, and the page is the FIRST of the range (not the count at the end)
    assert by["3"]["particulars"] == "Letter given by Witness One, Special Auditor [Bank], Co-operative Societies, Sample Town to P. Stn. Sample Town."
    assert (by["3"]["printed_raw"], by["3"]["printed_to"], by["3"]["pages_stated"]) == ("9", 13, 5)
    assert by["4"]["particulars"] == "Seizure Memo No. [7]" and by["4"]["printed_raw"] == "78"
    assert (by["5"]["particulars"], by["5"]["printed_raw"], by["5"]["printed_to"], by["5"]["doc_date"]) == ("Office Search Panchnama No. 10", "90", 90, "15.5.02")
    assert (by["6"]["printed_raw"], by["6"]["printed_to"], by["6"]["doc_date"]) == ("538", 541, None)   # no date written
    assert by["7"]["particulars"] == "Statement of Witness Two"                                          # the sign-off is not part of the last row


def test_a_line_whose_count_does_not_fit_its_range_is_not_taken_as_a_table_row() -> None:
    assert s4_index._table_row("9. Some paper 1.1.2002 10 to 12 7", "9. Some paper 1.1.2002 10 to 12 7") is None
    assert s4_index._table_row("1. 2. 3. 4. 5.", "1. 2. 3. 4. 5.") is None
