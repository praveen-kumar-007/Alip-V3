"""The tally compares the PAPER's words, and a memo's heading line is not a seized article. All text here is SYNTHETIC."""

from __future__ import annotations

from app.pipeline import s9_seizure


def test_a_numbered_heading_of_the_memo_form_is_not_an_article() -> None:
    pages = [(7, "SEIZURE PANCHNAMA\nThe following articles were seized:\n"
                 "1. Place of seizure :- Head Office, Sample Bank, Sample Town\n"
                 "2. Date and time of seizure : 19/03/2002, 11.00 hrs\n"
                 "3. Cheque No. 984100 for Rs. 5,59,419.44 dated 19/03/2002\n"
                 "4. Statement of account of Alpha Synthetic\n"
                 "5. Seized from :- Alpha Synthetic")]
    items, left_out = s9_seizure.parse_memo(pages)
    assert [i["no"] for i in items] == ["3", "4"]                                   # a statement of account IS an article
    assert [x["no"] for x in left_out] == ["1", "2", "5"] and all("heading of the memo form" in x["why"] for x in left_out)


def test_heading_words_inside_an_article_do_not_remove_it() -> None:
    for line in ("Police station diary extract dated 01/05/2002", "Letter stating the place of seizure", "One file of sections of the Act"):
        assert not s9_seizure.HEADING_LINE.match(line), line
