"""What a line states about itself: bank, book or account, period, pages. SYNTHETIC lines in the shapes of the real ones."""

from __future__ import annotations

from app.domain.details import bank_key, item_details, same_paper_reasons
from app.domain.identifiers import find_identifiers


def test_bank_period_and_pages_are_read_as_written() -> None:
    d = item_details("Xerox copy of the transactions done by Sample Trade Ltd. with ICICI Bank, as per book 604, "
                     "from dt. 01/04/2000 to 07/03/2001 — pages 1 to 7.")
    assert (d["bank_key"], d["period_from"], d["period_to"], d["pages"], d["pages_as_written"]) == ("icici", "2000-04-01", "2001-03-07", 7, "pages 1 to 7")
    assert item_details("Trial balance of Sample Trade Ltd. (99-00) — pages 1 to 18.") == {"pages": 18, "pages_as_written": "pages 1 to 18"}
    assert item_details("Xerox copy of the transactions with Indian Bank 301, 1 page")["pages"] == 1
    assert item_details("note-sheet bearing the sanction, Page Nos. 13, 14, 15.")["pages"] == 3
    assert item_details("One mobile handset of the Sample company.") == {}                  # nothing stated: nothing invented


def test_the_same_bank_is_recognised_in_its_written_forms() -> None:
    for a, b in (("IndusInd Bank 006-550703051", "Indus Ind 0006-550703-060"), ("N.D.C.C. Bank, Nagpur", "Nagpur District Central Co-op. Bank Ltd."),
                 ("Stan Chart FCNR", "Standard Chartered Bank"), ("Janata Sahakari Bank Ltd., Pune", "Janata Sahakari - CLT (1367)"),
                 ("The Maharashtra State Co-op. Bank", "M.S. Co-op. Bank, Mumbai")):
        ka, kb = bank_key(a), bank_key(b)
        assert ka and kb and ka[1] == kb[1], (a, b)
    assert bank_key("Punjab National Bank 13649")[1] == "punjabnational" and bank_key("with Canara Bank NSE CLT (160)")[1] == "canara"   # type: ignore[index]
    assert bank_key("One black telephone diary") is None


def test_a_book_number_is_an_account_number_and_other_numbers_keep_their_sort() -> None:
    got = {(f.kind, f.norm) for f in find_identifiers("transactions with ICICI Bank, as per book 2603; IndusInd 0006-550703-060; Account No. 2869")}
    assert {("account", "2603"), ("account", "6-550703-60"), ("account", "2869")} <= got
    other = {f.norm for f in find_identifiers("Bill No. 01/01/260 dt. 29/1/2002; Fax No. 0227812536; D.D. No. 767602; PAN No. AABFH 8408A; "
                                              "letter No. NDCC/SEC/02-03/325") if f.kind == "other"}
    assert other == {"BILL:1/1/260", "FAX:227812536", "DD:767602", "PAN:AABFH8408A", "REF:NDCC/SEC/2-3/325"}
    assert not [f for f in find_identifiers("Cheque book of Sample Bank, Fort Branch") if f.kind == "account"]   # "book of" is not a book number


def test_bank_and_period_together_propose_a_paper_and_never_one_of_them_alone() -> None:
    line = item_details("transactions with ICICI Bank, as per book 604, from dt. 01/04/2000 to 07/03/2001 — pages 1 to 7.")
    same = item_details("ICICI Bank Ltd. Statement of account for the period 01/04/2000 to 07/03/2001")
    other_period = item_details("ICICI Bank Ltd. Statement of account for the period 01/04/2001 to 29/01/2002")
    other_bank = item_details("HDFC Bank Statement of account for the period 01/04/2000 to 07/03/2001")
    assert same_paper_reasons(line, same, 7) == ["same bank (ICICI Bank)", "same period (from dt. 01/04/2000 to 07/03/2001)", "same number of pages (7)"]
    assert len(same_paper_reasons(line, same, 9)) == 2                                   # the pages differ: still proposed, without that reason
    assert same_paper_reasons(line, other_period, 7) == [] and same_paper_reasons(line, other_bank, 7) == []
    assert same_paper_reasons(item_details("Trial balance — pages 1 to 7."), same, 7) == []
