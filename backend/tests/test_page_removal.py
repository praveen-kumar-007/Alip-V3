"""Removing a stray page from an uploaded file (D-41, user's request of 6 December 2026): the PDF without the page,
every later page one up everywhere, nothing pointing past the end, the act in the audit log; a page that carries a
value the rules cannot read again is refused and nothing changes. SYNTHETIC papers only."""

from __future__ import annotations

from typing import Any

import pymupdf
import pytest

from app import cli
from app.config import get_settings
from app.core import storage
from app.db.session import one, rows, scalar, unit_of_work
from app.services import books, page_removal
from tests import synth
from tests.test_delete import ADMIN, build
from tests.test_pipeline_e2e import case  # noqa: F401  (fixture)


def _book(book_id: int) -> dict[str, Any]:
    with unit_of_work("t") as c:
        row = one(c, "SELECT * FROM book WHERE id = :b", {"b": book_id})
    assert row is not None
    return row


def _texts(book_id: int) -> dict[int, str]:
    with unit_of_work("t") as c:
        return {r["file_page"]: r["text"] for r in rows(c, """SELECT p.file_page, o.text FROM page p JOIN page_ocr o ON o.page_id = p.id
                                                               WHERE p.book_id = :b AND o.engine = 'pdftext'""", {"b": book_id})}


def test_a_stray_page_is_removed_for_good_and_every_later_page_moves_up(case: dict[str, Any]) -> None:  # noqa: F811
    cid = case["id"]
    _, supp = build(cid)
    before = _book(supp["id"])
    old_pdf = storage.original_path(cid, before["sha256"])
    texts = _texts(supp["id"])
    assert before["page_count"] == 3 and "Board Resolution" in texts[2]

    # a dry run changes nothing and leaves no file behind
    assert cli.main(["cli", "remove-pages", str(supp["id"]), "2", "loose", "slip", "--dry-run"]) == 0
    assert _book(supp["id"])["sha256"] == before["sha256"] and old_pdf.exists()
    assert not (get_settings().page_images_dir / f"{supp['id']}.renumbered").exists()

    assert cli.main(["cli", "remove-pages", str(supp["id"]), "2", "loose slip scanned into the register"]) == 0
    after = _book(supp["id"])
    assert after["page_count"] == 2 and after["sha256"] != before["sha256"]
    assert "file page(s) 2 removed" in (after["notes"] or "")
    new_pdf = storage.original_path(cid, after["sha256"])
    assert new_pdf.exists() and not old_pdf.exists() and storage.verify_original(new_pdf, after["sha256"])
    with pymupdf.open(new_pdf) as doc:
        assert doc.page_count == 2 and "Letter dated 16/04/2002" in doc[1].get_text()

    # old page 3 is now page 2, with its own reading and its own image; old page 2 is nowhere
    now = _texts(supp["id"])
    assert sorted(now) == [1, 2] and now[2] == texts[3] and not any("Board Resolution" in t for t in now.values())
    with unit_of_work("t") as c:
        imgs = [r["image_path"] for r in rows(c, "SELECT image_path FROM page WHERE book_id = :b ORDER BY file_page", {"b": supp["id"]})]
        assert imgs == [f"{supp['id']}/00001.png", f"{supp['id']}/00002.png"]
        assert all((get_settings().page_images_dir / p).exists() for p in imgs)
        assert not (get_settings().page_images_dir / f"{supp['id']}/00003.png").exists()
        # nothing points past the end, every page is covered, the search index was rebuilt on the new numbering
        assert scalar(c, "SELECT count(*) FROM check_span_outside_book WHERE book_id = :b", {"b": supp["id"]}) == 0
        assert scalar(c, "SELECT count(*) FROM check_pages_without_span WHERE book_id = :b", {"b": supp["id"]}) == 0
        assert scalar(c, "SELECT max(page_end) FROM handover_item WHERE book_id = :b", {"b": supp["id"]}) <= 2
        assert scalar(c, "SELECT max(page_end) FROM chunk WHERE book_id = :b", {"b": supp["id"]}) == 2
        assert scalar(c, "SELECT count(*) FROM chunk WHERE book_id = :b AND text LIKE '%Board Resolution%'", {"b": supp["id"]}) == 0
        logged = one(c, "SELECT before, after FROM audit_log WHERE action = 'book.pages_removed' AND entity_id = :b", {"b": str(supp["id"])})
        assert logged is not None and logged["before"]["pages_removed"] == [2] and logged["after"]["page_count"] == 2


def test_a_page_carrying_a_value_the_rules_cannot_read_again_is_refused(case: dict[str, Any]) -> None:  # noqa: F811
    cid = case["id"]
    book, _ = build(cid)
    with unit_of_work("t") as c:
        cited = one(c, "SELECT page_ref FROM charge_sheet_witness WHERE book_id = :b AND page_ref IS NOT NULL LIMIT 1", {"b": book["id"]})
    assert cited is not None
    before = _book(book["id"])
    with unit_of_work("a") as c, pytest.raises(books.Refused, match="cannot be read again"):
        page_removal.remove_pages(c, ADMIN, before, [cited["page_ref"]], "test")
    assert _book(book["id"])["sha256"] == before["sha256"] and storage.original_path(cid, before["sha256"]).exists()
    with unit_of_work("t") as c:
        assert scalar(c, "SELECT count(*) FROM page WHERE book_id = :b", {"b": book["id"]}) == len(synth.BUNDLE_PAGES)


def test_a_supplied_paper_follows_the_pages_of_its_span(case: dict[str, Any]) -> None:  # noqa: F811
    """A span a person widened or narrowed: the machine's supplied item takes the span's pages again (6 Dec 2026)."""
    from app.pipeline import s10_handover

    _, supp = build(case["id"])
    with unit_of_work("t") as c:
        item = one(c, """SELECT h.id, s.start_page, s.end_page FROM handover_item h JOIN segment_span s ON s.id = h.span_id
                         WHERE h.book_id = :b AND h.confirmed_by IS NULL AND h.created_by LIKE 'rule:%' LIMIT 1""", {"b": supp["id"]})
        assert item is not None
        c.exec_driver_sql("UPDATE alip.handover_item SET page_start = 1, page_end = 99, pages = 'stale' WHERE id = %s", (item["id"],))
    with unit_of_work("t") as c:
        s10_handover.run(c, supp["id"])
        now = one(c, "SELECT page_start, page_end, pages FROM handover_item WHERE id = :i", {"i": item["id"]})
    assert now is not None and (now["page_start"], now["page_end"]) == (item["start_page"], item["end_page"]) and now["pages"] != "stale"
