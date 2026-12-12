"""What one line of a seizure memo says about its article (5 December 2026): the amount with its unit, the date written
in words, original or xerox from the paper's words and not the reader's notes, the kind from the first keyword, the bank
written in full and under one key, and the memo's own structure (arrest forms, each person's list, totals).

Every line here is SYNTHETIC, written in the shapes of the lines of the first real file that were read wrongly."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.domain.details import bank_key
from app.domain.values import find_amounts, first_date, item_amount
from app.pipeline import s9_memos
from app.pipeline.s7_segments import classify_item_kind
from app.pipeline.s9_seizure import article_fields, same_article


def amount(text: str) -> Decimal | None:
    found = item_amount(text)
    return found.value if found else None


def test_an_amount_counts_its_unit_and_its_value_column_and_not_the_stamp_paper() -> None:
    assert find_amounts("purchase of Rs. 25 crore of securities")[0].value == Decimal(250_000_000)
    assert find_amounts("Rs. 5 lakh")[0].value == Decimal(500_000) and find_amounts("Rs. 5,000/-")[0].value == Decimal(5000)
    assert amount("Dt. 5.3.01 — purchase of Govt. security 11.83% (2014) of Rs. 25 crore — note-sheet") == Decimal("250000000.00")
    assert amount("Rs. 0.60 crore") == Decimal("6000000.00")
    assert amount("Paid cheque No. 600001 dt. 16.3.01 in the name of Sample Trade, for the amount of 15,14,80,000/-.") == Decimal("151480000.00")
    assert amount("1,00,000 = 00 Rs. One lap-top of the Sample company; old, used; price Rs.") == Decimal("100000.00")   # the value column
    assert amount("5000.00 One mobile handset of the Sample company") == Decimal("5000.00")
    assert amount("00=00 Xerox copy of one cheque of Sample Bank of Rs. 35,000/-, No. 000585") == Decimal("35000.00")   # nil in front
    assert amount("Letter of Comfort on stamp paper of Rs. 50/-, dt. 14 September 2000, Page Nos. 10 & 11.") is None
    assert amount("Document on stamp paper of Rs. 20/- regarding investment of Rs. 5 lakh in shares") == Decimal("500000.00")
    assert amount("00.00/- Passport in the name of Person One, old No. 1000000") is None
    assert amount("Dt. 23.3.01 — Govt. physical security 11.03% (2012)") is None                        # a rate and a year are not money


def test_a_date_with_the_month_in_words_is_a_date() -> None:
    for text, want in (("Book Debt Certificate dt. 29 March 2001, Page No. 9", date(2001, 3, 29)), ("dt. 14th September 2000", date(2000, 9, 14)),
                       ("Promissory Note, dt. 15 Sept. 2000", date(2000, 9, 15)), ("Fax dt. 5 March 01", date(2001, 3, 5)),
                       ("dated 08/03/2001 and 29 March 2001", date(2001, 3, 8))):
        found = first_date(text)
        assert found and found.value == want, text
    assert first_date("Rs. 5 may be paid") is None and first_date("the Marathi copy of 12 pages") is None


def test_the_readers_notes_decide_nothing_about_the_article() -> None:
    xerox = article_fields("Xerox copies of the cheques received by the Bank, Page Nos. 1 to 11. "
                           "[the cheque numbers are written in the original but are not legible enough to copy]")
    assert xerox["copy_kind"] == "xerox"
    cert = article_fields('Book Debt Certificate No. 75, dt. 29 March 2001, Page No. 9. [Endorsement in the left margin : "Received copy. Sd/- 1/5/2002"]')
    assert cert["date"] == date(2001, 3, 29) and cert["copy_kind"] == "unknown"
    assert article_fields("5,000 = 00 [as read] One mobile handset of the Sample company.")["quantity"] == "One"


def test_a_paper_about_a_thing_is_a_paper() -> None:
    for text, kind in (("Copy of the computer print-out of the cash transactions done by Sample Co.", "other"),
                       ("Notice sent by Solicitors to Sample Trade regarding return of cheques.", "letter"),
                       ("Statement of the details of the cheques received, total Rs. 1,00,000.", "other"),
                       ("Papers regarding one sonography machine gifted through a trust.", "other"),
                       ("Bills of the Sample company of the mobile phone No. 9800000000.", "other"),
                       ("The application form for opening a new account, bearing the photo of the director.", "other"),
                       ("1,00,000 = 00 Rs. One I.B.M. lap-top, its number 00-XX-0000.", "object"),
                       ("15,000 = 00 One Palm Top electronic diary.", "object"),
                       ("Fax acknowledgement receipt, Fax No. 0220000000.", "covering_letter"),
                       ("Two statements of Account No. 0000001 of Person One.", "bank_statement"),
                       ("Cheque No. 600001 dt. 21.5.01 in the name of Sample Bank.", "cheque"),
                       ("Letter stating that Contract Note No. 6753 was issued.", "letter")):
        assert classify_item_kind(text)[0] == kind, text


def test_a_bank_is_written_in_full_and_its_short_forms_share_one_key() -> None:
    assert bank_key("Fax sent to the Chief Officer, Maharashtra State Co-op. Bank Ltd., Fort, Mumbai") == (
        "Maharashtra State Co-op. Bank Ltd.", "maharashtrastatecoop")
    assert bank_key("Paid cheque in the name of Sample Trade (MSC Bank), for the amount")[1] == "maharashtrastatecoop"
    assert bank_key("The resolution sent to the Maha. State Co-op. Bank on dt. 25.3.02")[1] == "maharashtrastatecoop"
    assert bank_key("Account statement of N.D.C.C. Bank from dt. 1.4.2001") == ("N.D.C.C. Bank", "ndccb")
    assert bank_key("Copy of the Reconciliation Bank (Statement) of Sample Co.") is None


ARREST_FORM = """ARREST / COURT SURRENDER FORM
1. *Dist. Sample *P.S. Sample Town *Year 2002 *FIR No. 000/02 *Date 29/04/2002
2. Date, Time & Place of Arrest/Surrender : *Date 11/05/02 Time 15.00
3. Name of the Court (if surrendered) : ..................
4. *Acts and Sections : 406, 409 I.P.C. ..................
5. *Arrested and forwarded / Arrested and released on bail
6. Particulars of the Accused : ..................
1. 2. ..............................."""

PRODUCED = """PANCHNAMA (31) Date 19/6/2002
Description of the articles produced by Sr. No. 1, Shri Person One :-
1) 1,00,000 = 00 Rs. One lap-top of the Sample company; old, used; price Rs.
Description of the articles produced by Sr. No. 2, Shri Person Two :-
1) 1,00,000 = 00 Rs. One lap-top of the Sample company; old, used; price Rs.
2) 5,000 = 00 Rs. One mobile handset of the Sample company; old, used; price Rs.
2,05,000 = 00 Rs.
The articles of the above description were seized."""


def test_an_arrest_form_is_not_a_seizure_memo() -> None:
    lines = s9_memos.page_lines(ARREST_FORM)
    assert s9_memos.arrest_form(lines) and s9_memos.other_paper(lines)
    pages = [{"fp": 112, "text": ARREST_FORM, "family": True}, {"fp": 113, "text": ARREST_FORM, "family": True}]
    assert s9_memos.group_memos(pages) == []                                    # before 5 December 2026: one memo of 8 "articles"


def test_each_persons_list_has_its_heading_and_the_total_is_no_part_of_an_article() -> None:
    got = s9_memos.read_articles([(307, PRODUCED)])["items"]
    assert [(i["no"], i["list_heading"]) for i in got] == [
        ("1", "articles produced by Sr. No. 1, Shri Person One"), ("1", "articles produced by Sr. No. 2, Shri Person Two"),
        ("2", "articles produced by Sr. No. 2, Shri Person Two")]
    assert all("produced by" not in i["description"] and "2,05,000" not in i["description"] for i in got)


def test_the_same_article_is_known_however_its_number_and_tail_are_copied() -> None:
    stored = {"item_no_as_written": "1", "description": "5,000 = 00 One mobile handset of the Sample company; old, used; price Rs."}
    assert same_article(stored, "(1)", "5,000 = 00 [as read] One mobile handset of the Sample company; old, used.")
    assert same_article(stored, "1)", "One mobile handset of the Sample company")
    assert not same_article(stored, "2", "5,000 = 00 One mobile handset of the Sample company")         # another number
    assert not same_article(stored, "1", "One laptop of the Sample company")                             # other words
