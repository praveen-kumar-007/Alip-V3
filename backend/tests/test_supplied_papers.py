"""The division of an additional-documents file into papers (D-39). Pure rules; every text here is SYNTHETIC, written in
the shape of the typed copies (source banners, bracketed notes of the typist), not copied from any real paper."""

from __future__ import annotations

from app.pipeline.s10a_supplied_papers import PageView, divide, kind_of_page

BODY = " The figures for the year are set out in the statement that follows, with the notes forming part of it."


def _views(texts: list[str], start: int = 1, filler: set[int] | None = None) -> list[PageView]:
    """Pages; a page of content gets a sentence of body text, as a real page has (a title page stays short)."""
    def full(t: str) -> str:
        return t if (not t or t.startswith("[") or len(t.split()) <= 4) else t + BODY
    return [PageView(start + i, full(t), None, (start + i) in (filler or set())) for i, t in enumerate(texts)]


def test_divider_then_source_then_mark_is_one_paper_and_a_new_mark_starts_the_next() -> None:
    papers = divide(_views([
        "Synthetic Finance Statement",                                                     # a divider page
        "[Source page 1 of 9] 1. ALPHA SYNTHETIC LIMITED NOTES TO THE ACCOUNTS",
        "[Source page 2 of 9] 2. ALPHA SYNTHETIC LIMITED BALANCE SHEET",
        "[Source page 3 of 9] [Typed text: none. This page contains only handwriting in Marathi (Devanagari), translated below.]",
        "[Source page 4 of 9] [Handwritten in red ink, top right: \"ART-ZZ-13\"] BETA SYNTHETIC LIMITED FINANCIAL STATEMENTS",
        "[Source page 5 of 9] 1. AUDITOR'S REPORT TO THE SHAREHOLDERS OF BETA SYNTHETIC LIMITED",
    ]))
    assert [(p.start, p.end) for p in papers] == [(1, 4), (5, 6)]
    assert papers[0].title == "Synthetic Finance Statement"
    assert papers[1].rule == "mark" and papers[1].mark == "ART-ZZ-13" and papers[1].title.startswith("ART-ZZ-13")


def test_page_numbers_restarting_start_a_new_paper_but_a_cover_before_page_one_does_not() -> None:
    papers = divide(_views([
        "Synthetic Securities Ledger",
        "[Front cover of a synthetic exercise book] Label pasted on the cover: Register No. 1",
        "(1) Date / remarks Security Particulars 01/01/2001",
        "(2) Date / remarks Security Particulars 02/01/2001",
        "(3) Date / remarks Security Particulars 03/01/2001",
        "(1) Date / remarks Security Particulars 01/02/2001",
        "(2) Date / remarks Security Particulars 02/02/2001",
    ]))
    assert [(p.start, p.end, p.rule) for p in papers] == [(1, 5, "first page"), (6, 7, "restart")]


def test_running_header_change_starts_a_paper() -> None:
    papers = divide(_views([
        "GAMMA SYNTHETIC LIMITED PROFIT AND LOSS ACCOUNT",
        "GAMMA SYNTHETIC LIMITED BALANCE SHEET AS AT",
        "GAMMA SYNTHETIC LIMITED NOTES TO ACCOUNTS",
        "MINUTE BOOK RECORD OF PROCEEDINGS HELD AT DELTA",
        "MINUTE BOOK RECORD OF PROCEEDINGS HELD AT DELTA",
    ]))
    assert [(p.start, p.end) for p in papers] == [(1, 3), (4, 5)]
    assert papers[1].rule in ("header", "title")


def test_closing_pages_never_start_and_blank_inside_is_absorbed_but_not_at_the_edge() -> None:
    papers = divide(_views([
        "EPSILON SYNTHETIC REGISTER page entries",
        "",                                                                                # a blank page inside (filler)
        "EPSILON SYNTHETIC REGISTER page entries continued",
        "[Page 18: the back of a sheet, otherwise blank, carrying the handwritten seizure endorsement]",
        "",                                                                                # a blank page at the edge (filler)
    ], filler={2, 5}))
    assert [(p.start, p.end) for p in papers] == [(1, 4)]


def test_kinds_of_pages() -> None:
    assert kind_of_page("HTL Synthetic Ledger") == "divider"
    assert kind_of_page("[Cover of the minute book. Dark blue binding]") == "cover"
    assert kind_of_page("[Handwritten sheet - the text below is a translation of the handwritten Marathi]") == "closing"
    assert kind_of_page("1. AUDITOR'S REPORT TO THE SHAREHOLDERS OF SYNTHETIC LIMITED I have audited the accounts.") == "content"


def test_a_page_that_continues_a_sentence_is_not_a_new_paper() -> None:
    papers = divide(_views([
        "MINUTES OF THE MEETING OF THE BOARD OF SYNTHETIC LIMITED HELD AT",
        "MINUTES OF THE MEETING OF THE BOARD OF SYNTHETIC LIMITED HELD AT",
        "RESOLVED FURTHER THAT the bank be informed of this resolution",
        "(continued) the overall position of the company was explained",
        "transfer of shares and all such acts as may be necessary",
    ]))
    assert [(p.start, p.end) for p in papers] == [(1, 5)]


def test_inside_one_scanned_bundle_a_new_heading_is_not_a_new_paper() -> None:
    papers = divide(_views([
        "[Source page 1 of 4] MINUTES OF THE SYNTHETIC SOCIETY MEETING HELD ON",
        "[Source page 2 of 4] MINUTES OF THE SYNTHETIC SOCIETY MEETING HELD ON",
        "[Source page 3 of 4] MINUTES OF THE SYNTHETIC SOCIETY MEETING HELD ON",
        "[Source page 4 of 4] Administrative resolution dated 30.10.2002 Subject No. 1 regarding renewal",
    ]))
    assert [(p.start, p.end) for p in papers] == [(1, 4)]
