"""Normalisation rules (prompts Step 15 item 4, architecture 17.1). No database.

Every example value below is one the specification itself prints (cheques 984100, 550703, 13649, 016105;
amount Rs. 24,76,52,925; report numbers 116/02 and 116/2002; sections '406, 409, 420 ... 120B'). No format
is invented here; formats from the real Valsad pages are still to be added (docs/BUILD_STATUS.md).
"""

from datetime import date
from decimal import Decimal

import pytest

from app.domain.identifiers import find_identifiers, normalise_identifier
from app.domain.text import ascii_digits, has_digit, keyword_tokens, text_hash
from app.domain.values import (
    find_amounts,
    find_dates,
    is_not_stated,
    normalise_report_no,
    read_copy_kind,
    tokenise_sections,
)


@pytest.mark.parametrize(("written", "norm"), [
    ("984100", "984100"),
    ("No. 984100", "984100"),          # spec 17.1: "No. 984100" and "984100" compare equal
    ("no.984100", "984100"),
    ("016105", "16105"),               # leading zero dropped in the normalised form only
    ("16105", "16105"),
    ("9,84,100", "984100"),            # Indian digit grouping
    ("984 100", "984100"),
    ("०१६१०५", "16105"),               # Devanagari digits
    ("000", "0"),
    ("AB/95/2004", "AB/95/2004"),
    ("AB/095/2004", "AB/95/2004"),
    ("G.P. 68/03", "GP68/3"),
    ("G.P. 068/03", "GP68/3"),         # padding zeros after letters too (found by the adversarial review)
    ("Nos. 12", "12"),
])
def test_normalise_identifier(written: str, norm: str) -> None:
    assert normalise_identifier(written) == norm


def test_leading_zero_forms_compare_equal_but_written_form_is_kept() -> None:
    a, b = find_identifiers("Cheque No. 016105")[0], find_identifiers("cheque 16105")[0]
    assert a.norm == b.norm == "16105"
    assert a.as_written == "016105"           # the written form is untouched


def test_find_identifiers_kinds_and_lists() -> None:
    got = find_identifiers("Cheque no. 550703, 550704 and 550705 of account no. 12345678; contract note No. 6577")
    assert [(f.kind, f.norm) for f in got] == [
        ("cheque", "550703"), ("cheque", "550704"), ("cheque", "550705"),
        ("account", "12345678"), ("contract_note", "6577")]


def test_find_identifiers_does_not_invent() -> None:
    assert find_identifiers("One black CD marked ALIP-A") == []
    assert find_identifiers("dated 13/09/2002 at 19:30") == []


def test_digits_and_hash() -> None:
    assert ascii_digits("पृष्ठ १४ / ૧૫") == "पृष्ठ 14 / 15"
    assert has_digit("नं १४") and not has_digit("panchnama")
    assert text_hash("Page  ONE\n of the report") == text_hash("page one of the report")
    assert text_hash("cheque 984100") != text_hash("cheque 984106")


def test_keyword_tokens_keep_compound_references_whole_and_in_parts() -> None:
    toks = keyword_tokens("Charge Sheet No. 116/02 u/s 120B")
    assert "116/02" in toks and "116" in toks and "02" in toks and "120b" in toks


def test_dates_day_first_and_invalid_dates_skipped() -> None:
    got = find_dates("dated 03/07/2002 and 03.07.2001; also 31/02/2002 and 10-12-02")
    assert [d.value for d in got] == [date(2002, 7, 3), date(2001, 7, 3), date(2002, 12, 10)]
    assert got[2].two_digit_year and not got[0].two_digit_year
    assert got[0].as_written == "03/07/2002"


def test_amounts_indian_grouping() -> None:
    got = find_amounts("Rs. 24,76,52,925 against Rs. 5,59,419.44")
    assert [a.value for a in got] == [Decimal("247652925"), Decimal("559419.44")]


def test_report_number_variants_share_one_key_and_different_numbers_do_not() -> None:
    assert normalise_report_no("116/02") == normalise_report_no("116/2002") == "116/2002"
    assert normalise_report_no("I-110/03") == "110/2003"
    # 179/03, 70/2003 and 79/03 are three DIFFERENT written numbers: they must not collapse (section 9.4)
    assert len({normalise_report_no(x) for x in ("179/03", "70/2003", "79/03")}) == 3
    assert normalise_report_no("no number here") is None


def test_sections_tokenised_and_bare_120_flagged() -> None:
    got = tokenise_sections("IPC 406, 409, 420, 421, 422, 423, 120B, 467, 468, 34")
    assert [s.section for s in got] == ["406", "409", "420", "421", "422", "423", "120B", "467", "468", "34"]
    assert {s.act for s in got} == {"IPC"}
    bare = tokenise_sections("u/s 420, 120 IPC")
    assert [(s.section, s.flag is not None) for s in bare] == [("420", False), ("120", True)]


def test_sections_are_not_read_from_a_crime_number() -> None:
    # part 7: "Never read a section from a page that only quotes a crime number"
    assert tokenise_sections("I-CR No. 93/2002 of Navsari Town Police Station") == []


def test_copy_kind_from_wording_only_never_guessed() -> None:
    assert read_copy_kind("Xerox copy of cheque 550703")[0] == "xerox"
    assert read_copy_kind("attested copy of the resolution")[0] == "xerox"
    assert read_copy_kind("Original cheque 550703")[0] == "original"
    assert read_copy_kind("Cheque 016105") == ("unknown", None)
    assert read_copy_kind("xerox of the original cheque") == ("unknown", None)   # both words: a person decides


@pytest.mark.parametrize("cell", ["-", "—", "Nil", "Not specified", "(Not specified in the document)", "N.A."])
def test_not_stated_cells(cell: str) -> None:
    assert is_not_stated(cell)


def test_a_real_item_is_not_not_stated() -> None:
    assert not is_not_stated("G.P. 68/03, 71/03")


# ---- cases found by the adversarial review of 30 Nov 2026 (docs/reviews/adversarial_review.md, H3-H5) ----
def test_a_number_never_swallows_the_date_that_follows_it() -> None:
    got = find_identifiers("Cheque No. 984100 12/03/2002 for Rs. 5,59,419.44")
    assert [(f.kind, f.as_written, f.norm) for f in got] == [("cheque", "984100", "984100")]
    assert [(f.kind, f.norm) for f in find_identifiers("cheque no. 9,84,100")] == [("cheque", "984100")]


def test_letters_inside_a_word_are_not_a_keyword() -> None:
    assert find_identifiers("an act of misrepresentation by the accused") == []       # 'sr' inside a word is not 'Sr. No'
    assert [(f.kind, f.norm) for f in find_identifiers("serial no. SN-12345")] == [("serial", "SN-12345")]
    assert find_amounts("registers 2001-02 and cheque numbers 984100") == []          # 'rs' inside 'registers' / 'numbers'
    assert [a.value for a in find_amounts("Rs 500 and Rs. 1,000")] == [Decimal("500"), Decimal("1000")]


def test_sections_go_to_their_own_act() -> None:
    got = {(s.act, s.section) for s in tokenise_sections("u/s 420 IPC and 66 IT Act")}
    assert got == {("IPC", "420"), ("Other", "66")}                                   # 66 is NOT filed under IPC
    assert {(s.act, s.section) for s in tokenise_sections("Sections 406, 420 IPC dated 12/03/2002")} == {("IPC", "406"), ("IPC", "420")}
    assert {(s.act, s.section) for s in tokenise_sections("IPC 406, 420 and CrPC 173")} == {("IPC", "406"), ("IPC", "420"), ("CrPC", "173")}
    assert all(s.act != "BSA" for s in tokenise_sections("Sections 5 jobs and 6 others"))
