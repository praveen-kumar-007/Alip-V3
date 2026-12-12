"""Typed pages are read from their own text alone (decision D-19). All papers here are SYNTHETIC (tests/synth.py)."""

from __future__ import annotations

from typing import Any

import pymupdf
import pytest

from app import config
from app.db.session import rows, scalar, unit_of_work
from app.pipeline import runner
from app.pipeline.ocr import engines
from tests import synth
from tests.test_pipeline_e2e import case, events, upload  # noqa: F401  (the fixture and the helpers of the main story)


def test_a_typed_page_is_told_from_a_scan_with_a_searchable_layer() -> None:
    doc = pymupdf.open()
    typed = doc.new_page()
    typed.insert_text((72, 100), "SYNTHETIC typed page. Charge Sheet No. 116/2002, pages 1 to 3.")
    assert engines.is_typed_page(typed)

    scan = doc.new_page()                                   # a picture of paper with the scanner's invisible OCR text over it
    picture = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 200, 280), False)
    picture.clear_with(200)
    scan.insert_image(scan.rect, pixmap=picture)
    scan.insert_text((72, 100), "SYNTHETIC scanned page. Charge Sheet No. 116/2002, pages 1103.", render_mode=3)
    assert not engines.is_typed_page(scan)

    hidden = doc.new_page()                                 # invisible text with no picture: still not what the page shows
    hidden.insert_text((72, 100), "SYNTHETIC invisible text that no reader of the page can see at all.", render_mode=3)
    assert not engines.is_typed_page(hidden)
    assert not engines.is_typed_page(doc.new_page())        # an empty page

    # A page whose own text is only a stamp or a page number has no text to read from: it must go to the picture readers.
    # Seen on 5 December 2026: such a page of a 2,450-page file passed as "typed", was read by nobody, and stopped the file.
    stamp = doc.new_page()
    stamp.insert_text((72, 100), "Scan page 2 of 3 pages")           # 22 characters drawn, 17 of them letters and figures
    assert engines.is_typed_page(stamp) and not engines.has_usable_text_layer(stamp) and engines.read_pdftext(stamp, None, "eng") is None
    assert engines.has_usable_text_layer(doc[0])


def test_a_typed_file_with_a_page_that_has_almost_no_text_is_read_to_the_end(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setenv("ALIP_OCR_TRUST_TYPED_TEXT", "true")
    config.get_settings.cache_clear()
    book = upload(case["id"], synth.STAMP_ONLY_PAGES)
    ran = runner.run_pending()
    ev = events(book["job_id"])
    assert "gate_blocked" not in {e["level"] for e in ev.values()} and ran[0][1] == "waiting_review"
    with unit_of_work("test") as c:
        assert scalar(c, "SELECT count(*) FROM page p WHERE p.book_id = :b AND NOT EXISTS (SELECT 1 FROM page_ocr o WHERE o.page_id = p.id)", {"b": book["id"]}) == 0
        assert [r["file_page"] for r in rows(c, "SELECT file_page FROM page WHERE book_id = :b AND typed_text ORDER BY 1", {"b": book["id"]})] == [1, 3]
        assert {r["engine"] for r in rows(c, "SELECT o.engine FROM page_ocr o JOIN page p ON p.id = o.page_id WHERE p.book_id = :b AND p.file_page = 2", {"b": book["id"]})} == {"paddle"}


def test_typed_pages_are_not_sent_to_ocr_and_raise_no_reading_issues(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setenv("ALIP_OCR_TRUST_TYPED_TEXT", "true")
    config.get_settings.cache_clear()
    book = upload(case["id"], synth.BUNDLE_PAGES)           # the stand-in second engine misreads a cheque number
    ran = runner.run_pending()
    ev = events(book["job_id"])
    with unit_of_work("test") as c:
        typed = {r["file_page"] for r in rows(c, "SELECT file_page FROM page WHERE book_id = :b AND typed_text", {"b": book["id"]})}
        by_engine = rows(c, """SELECT p.file_page, o.engine FROM page_ocr o JOIN page p ON p.id = o.page_id
                               WHERE p.book_id = :b ORDER BY 1, 2""", {"b": book["id"]})
        assert typed == set(range(1, 13)) - {11}                                       # every page but the blank one
        assert {r["file_page"] for r in by_engine if r["engine"] == "paddle"} == {11}  # only the page with no text of its own
        assert {r["file_page"] for r in by_engine if r["engine"] == "pdftext"} == typed
        assert scalar(c, "SELECT count(*) FROM ocr_disagreement") == 0
        assert scalar(c, "SELECT count(*) FROM issue WHERE kind IN ('ocr_digit_disagreement', 'poor_page')") == 0
        # the two-readings check no longer counts typed pages: only the blank page, which one engine read, is reported
        assert ev["ocr"]["stats"]["pages_with_fewer_than_two_readings"] == 1
        # the exact text still feeds everything after it: the parts are read as in the main story
        assert scalar(c, "SELECT count(*) FROM charge_sheet_offence") == 3
    assert ev["ocr"]["stats"]["typed_pages_read_from_their_own_text"] == 11 and ev["compare"]["stats"]["typed_pages_not_compared"] == 11
    assert ran[0][1] == "waiting_review" and all(e["level"] in ("ok", "warn") for e in ev.values())
