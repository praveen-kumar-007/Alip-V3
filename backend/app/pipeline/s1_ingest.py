"""Stage 1: ingest and the page layer (architecture 4 and 9.1; prompts Steps 4 and 8).

Two functions, run at two moments:
  render_pages()       right after upload: one image per page at a fixed DPI, the image hash, whether the
                       page has a text layer. The page ROWS were already created inside the upload request.
  detect_page_layer()  after OCR (it needs the page text): the printed page number, the typed-part counter
                       ("Page N of 50"), and an issue wherever the offset changes or no number is found.

Three numberings are never mixed: FILE page (position in the PDF, used for every citation), PRINTED page
(the number on the paper) and TYPED PART. page_offset is computed by the database, never by this code.
"""

from __future__ import annotations

import hashlib
import re
from itertools import pairwise
from typing import Any

import pymupdf
from sqlalchemy import Connection

from app.config import get_settings
from app.core.storage import original_path
from app.db.session import execute, rows
from app.domain.text import ascii_digits
from app.pipeline import progress
from app.pipeline.common import StageResult, get_book, lines_of, page_texts, raise_issue


def render_pages(conn: Connection, book_id: int) -> StageResult:
    s = get_settings()
    book = get_book(conn, book_id)
    out_dir = s.page_images_dir / str(book_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    rendered = 0
    with pymupdf.open(original_path(book["case_id"], book["sha256"])) as doc:
        if doc.page_count != book["page_count"]:
            raise RuntimeError(f"book {book_id}: the stored file has {doc.page_count} pages, the database says {book['page_count']}")
        for index in range(doc.page_count):
            progress.tick(index, doc.page_count)
            file_page = index + 1
            page = doc[index]
            target = out_dir / f"{file_page:05d}.png"
            pix = page.get_pixmap(dpi=s.render_dpi, alpha=False)
            if not target.exists():
                pix.save(target)
                rendered += 1
            # image hash: SHA-256 of a small greyscale render, so the same scan saved twice hashes the same
            small = page.get_pixmap(dpi=50, colorspace=pymupdf.csGRAY, alpha=False)
            image_hash = hashlib.sha256(small.samples).hexdigest()
            ink = sum(1 for px in small.samples if px < 128) / max(len(small.samples), 1)
            has_text = len(page.get_text("text").strip()) >= 20
            execute(conn, """UPDATE page SET image_path = :p, width_px = :w, height_px = :h, image_hash = :ih, ink_ratio = :ink,
                             has_text_layer = :t WHERE book_id = :b AND file_page = :f""",
                    {"p": f"{book_id}/{file_page:05d}.png", "w": pix.width, "h": pix.height, "ih": image_hash, "ink": round(ink, 5),
                     "t": has_text, "b": book_id, "f": file_page})
    execute(conn, "UPDATE book SET render_dpi = :d WHERE id = :b AND render_dpi IS NULL", {"d": s.render_dpi, "b": book_id})
    missing = rows(conn, "SELECT file_page FROM page WHERE book_id = :b AND (image_path IS NULL OR image_hash IS NULL)", {"b": book_id})
    if missing:
        raise RuntimeError(f"book {book_id}: pages without an image after rendering: {[m['file_page'] for m in missing][:10]}")
    return StageResult("ingest", {"pages": book["page_count"], "images_rendered": rendered, "dpi": s.render_dpi})


# --------------------------------------------------------------------------- page layer
_TYPED_PART = re.compile(r"\bpage\s+([0-9]{1,3})\s+of\s+([0-9]{1,4})\b", re.IGNORECASE)
_ALONE = re.compile(r"^[\s\-–—.:|()\[\]]*(?:page|pg\.?|p\.|पृष्ठ|पान|પાનું|પૃષ્ઠ)?\s*(?:no\.?|क्र\.?)?\s*[\-–—.:]*\s*([0-9]{1,4})[\s\-–—.:|()\[\]/]*$", re.IGNORECASE)
_AT_EDGE = re.compile(r"^(?:([0-9]{1,4})\s{2,}\S.*|.*\S\s{2,}([0-9]{1,4}))$")


def read_printed_number(text: str) -> tuple[int | None, str | None, float, str | None, tuple[int, int] | None]:
    """(printed page, characters as read, confidence, where, typed part (n, of)).

    Looked for on the top lines first, then the bottom lines (rule 4.1.1). A "Page N of M" line is the
    typed-part counter, never the printed page (rule 4.1.5). Nothing found -> None: no guess is made."""
    lines = lines_of(text)
    typed = None
    for ln in lines[:4] + lines[-3:]:
        m = _TYPED_PART.search(ascii_digits(ln))
        if m:
            typed = (int(m.group(1)), int(m.group(2)))
            break
    candidates = [(ln, "top_line", 0.90) for ln in lines[:3]] + [(ln, "bottom_line", 0.75) for ln in lines[-2:]]
    for ln, where, conf in candidates:
        norm = ascii_digits(ln)
        if _TYPED_PART.search(norm):
            continue
        m = _ALONE.match(norm)
        if m and not (len(m.group(1)) == 4 and 1900 <= int(m.group(1)) <= 2100 and "p" not in norm.lower()):
            return int(m.group(1)), ln, conf, where, typed       # a bare 4-digit year on a line is left unread, not taken for a page
    for ln, where, conf in candidates[:1]:                       # a number set apart at an edge of the top line
        norm = ascii_digits(ln)
        if _TYPED_PART.search(norm):
            continue
        m = _AT_EDGE.match(norm)
        if m:
            return int(m.group(1) or m.group(2)), ln, conf - 0.30, where, typed
    return None, None, 0.0, None, typed


def detect_page_layer(conn: Connection, book_id: int) -> StageResult:
    book = get_book(conn, book_id)
    texts = page_texts(conn, book_id)
    part_no, last_part_page, found = 0, None, 0
    for file_page in sorted(texts):
        info = texts[file_page]
        printed, raw, conf, where, typed = read_printed_number(info["text"])
        typed_part_no = part_page = None
        if typed:
            part_page = typed[0]
            if last_part_page is None or part_page <= last_part_page:
                part_no += 1                                    # the counter restarted: a new typed part
            last_part_page, typed_part_no = part_page, part_no
        found += printed is not None
        # A number a person entered is never replaced by the machine.
        execute(conn, """UPDATE page SET printed_page = :pp, printed_page_raw = :raw, printed_page_confidence = :c,
                         printed_page_source = :src, typed_part_no = :tp, part_page = :ppg
                         WHERE id = :id AND printed_page_source IS DISTINCT FROM 'person'""",
                {"pp": printed, "raw": raw, "c": conf if printed is not None else None, "src": where,
                 "tp": typed_part_no, "ppg": part_page, "id": info["page_id"]})
    changes = _raise_offset_issues(conn, book)
    unnumbered = _raise_unnumbered_issues(conn, book)
    return StageResult("page_layer", {"pages": len(texts), "printed_numbers_found": found,
                                      "offset_changes": changes, "runs_without_number": unnumbered,
                                      "typed_parts": part_no})


def _raise_offset_issues(conn: Connection, book: dict[str, Any]) -> int:
    """An issue for every change of offset between two numbered pages (rule 4.1.3)."""
    numbered = rows(conn, """SELECT id, file_page, printed_page, page_offset FROM page
                             WHERE book_id = :b AND printed_page IS NOT NULL ORDER BY file_page""", {"b": book["id"]})
    changes = 0
    for prev, cur in pairwise(numbered):
        if cur["page_offset"] == prev["page_offset"]:
            continue
        changes += 1
        file_gap, printed_gap = cur["file_page"] - prev["file_page"], cur["printed_page"] - prev["printed_page"]
        if printed_gap > file_gap > 0:
            absent = list(range(prev["printed_page"] + 1, cur["printed_page"]))[: printed_gap - file_gap + 5]
            what = (f"printed pages {absent[0]} to {cur['printed_page'] - 1} do not appear between file page "
                    f"{prev['file_page']} (printed {prev['printed_page']}) and file page {cur['file_page']} "
                    f"(printed {cur['printed_page']})")
        elif printed_gap <= 0:
            what = (f"the printed number goes back or repeats: file page {prev['file_page']} is printed "
                    f"{prev['printed_page']}, file page {cur['file_page']} is printed {cur['printed_page']}")
        else:
            what = (f"file page {prev['file_page']} is printed {prev['printed_page']} and file page "
                    f"{cur['file_page']} is printed {cur['printed_page']}: {file_gap - printed_gap} more file pages than printed numbers")
        raise_issue(conn, kind="offset_change", severity="high", case_id=book["case_id"], book_id=book["id"],
                    page_id=cur["id"],
                    description=f"Offset changes from {prev['page_offset']} to {cur['page_offset']}: {what}. "
                                "Look at the scan: a page may be missing, or a number may be misread.",
                    details={"from_file_page": prev["file_page"], "to_file_page": cur["file_page"],
                             "from_printed": prev["printed_page"], "to_printed": cur["printed_page"],
                             "offset_before": prev["page_offset"], "offset_after": cur["page_offset"]},
                    dedupe_key=f"offset:{book['id']}:{prev['file_page']}:{cur['file_page']}:{prev['printed_page']}:{cur['printed_page']}")
    return changes


def _raise_unnumbered_issues(conn: Connection, book: dict[str, Any]) -> int:
    """One issue per unbroken run of pages on which no printed number was found (Step 8.3: NULL and an issue)."""
    pages = rows(conn, "SELECT id, file_page, printed_page FROM page WHERE book_id = :b ORDER BY file_page", {"b": book["id"]})
    runs, start = [], None
    for p in pages:
        if p["printed_page"] is None and start is None:
            start = p
        if p["printed_page"] is not None and start is not None:
            runs.append((start, p["file_page"] - 1))
            start = None
    if start is not None:
        runs.append((start, pages[-1]["file_page"]))
    for first, last in runs:
        span = f"file page {first['file_page']}" if first["file_page"] == last else f"file pages {first['file_page']} to {last}"
        raise_issue(conn, kind="printed_page_not_found", severity="low", case_id=book["case_id"], book_id=book["id"],
                    page_id=first["id"],
                    description=f"No printed page number was read on {span}. The number is left empty, not guessed.",
                    details={"from_file_page": first["file_page"], "to_file_page": last},
                    dedupe_key=f"noprinted:{book['id']}:{first['file_page']}:{last}")
    return len(runs)
