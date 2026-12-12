"""Stage 2: read every page with each configured engine (architecture 6.2, 9.2; prompts Steps 5 and 6).

One page_ocr row per page per engine. A reading is never overwritten: if the row exists the engine is not
run again for that page (the database also refuses a change of text). An engine that is not installed is
REPORTED as an issue; the stage does not pretend it ran.

Check (9.2): every page has at least two readings. A page with fewer gets an issue.

TYPED PAGES (decision D-19 of 1 December 2026): a page whose words are real, visible text of the file is read
from that text alone. The image engines are not run on it and it is exempt from the two-readings check: its
text is exact, and OCR of an exact page only adds mistakes. Scanned pages are read by both engines as before.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pymupdf
from sqlalchemy import Connection

from app.config import get_settings
from app.core.storage import original_path
from app.db.session import execute, rows, scalar
from app.domain.text import text_hash
from app.pipeline import progress
from app.pipeline.common import READING_ORDER, StageResult, get_book, raise_issue
from app.pipeline.ocr.engines import ENGINES, NEEDS_PDF_PAGE, EngineUnavailable, has_usable_text_layer, is_typed_page

Outcome = tuple[str, str, Any]     # engine, 'read' | 'skipped' | 'unavailable' | 'failed', the reading or the reason


def run(conn: Connection, book_id: int) -> StageResult:
    s = get_settings()
    book = get_book(conn, book_id)
    engines = [e for e in s.ocr_engines if e in ENGINES]
    unknown = [e for e in s.ocr_engines if e not in ENGINES]
    if unknown:
        raise RuntimeError(f"unknown OCR engine(s) in ALIP_OCR_ENGINES: {unknown}")
    pages = rows(conn, "SELECT id, file_page, image_path FROM page WHERE book_id = :b ORDER BY file_page", {"b": book_id})
    done = {(r["page_id"], r["engine"]) for r in rows(
        conn, "SELECT o.page_id, o.engine FROM page_ocr o JOIN page p ON p.id = o.page_id WHERE p.book_id = :b", {"b": book_id})}
    written: dict[str, int] = dict.fromkeys(engines, 0)
    unavailable: dict[str, str] = {}
    failures: dict[str, int] = {}
    (s.ocr_dir / str(book_id)).mkdir(parents=True, exist_ok=True)
    workers = max(1, s.ocr_workers)
    typed: set[int] = set()            # pages read from their own text alone: the image engines are not run on them
    with pymupdf.open(original_path(book["case_id"], book["sha256"])) as doc, ThreadPoolExecutor(max_workers=workers, thread_name_prefix="ocr") as pool:
        if s.ocr_trust_typed_text and "pdftext" in engines:
            # A page is read from its own text only when that text amounts to something. Seen on 5 December 2026: one page of
            # a 2,450-page file passed as typed with under 20 characters in its text layer; the text reader gave nothing, the
            # picture readers were not run "because it is typed", the page had no reading at all, and the whole file stopped
            # at the next gate. Such a page is now read from its picture like a scan.
            typed = {p["id"] for p in pages if is_typed_page(doc[p["file_page"] - 1]) and has_usable_text_layer(doc[p["file_page"] - 1])}
        execute(conn, "UPDATE page SET typed_text = (id = ANY(:ids)) WHERE book_id = :b", {"ids": list(typed), "b": book_id})

        def read(page: dict[str, Any], engine: str, pdf_page: Any) -> Outcome:
            """One engine on one page. Never raises: the outcome says what happened, and the main thread records it."""
            if engine in unavailable:
                return engine, "skipped", None
            image = s.page_images_dir / page["image_path"] if page["image_path"] else None
            try:
                return engine, "read", ENGINES[engine](pdf_page, image, s.ocr_langs)
            except EngineUnavailable as exc:
                return engine, "unavailable", str(exc)
            except Exception as exc:                            # the engine itself failed (bad install, model missing, crash on a page)
                return engine, "failed", f"{type(exc).__name__}: {exc}"

        def read_page(page: dict[str, Any]) -> list[Outcome]:
            """The engines that read the page IMAGE, in a worker thread. They are given no PDF page: PyMuPDF objects
            must stay in the thread that opened the file."""
            if page["id"] in typed:
                return []
            return [read(page, e, None) for e in engines if e not in NEEDS_PDF_PAGE and (page["id"], e) not in done]

        # With one worker everything runs here, in page order, exactly as before. With more, the image engines of
        # several pages run side by side (Tesseract is a separate program and ONNX Runtime releases the interpreter
        # lock, so the cores are really used); the results still come back, and are stored, in page order.
        image_results = pool.map(read_page, pages) if workers > 1 else None
        for n, page in enumerate(pages):
            progress.tick(n, len(pages))
            pdf_page = doc[page["file_page"] - 1]
            if image_results is None:
                outcomes = [read(page, e, pdf_page) for e in engines
                            if (page["id"], e) not in done and (e in NEEDS_PDF_PAGE or page["id"] not in typed)]
            else:
                outcomes = [read(page, e, pdf_page) for e in engines if e in NEEDS_PDF_PAGE and (page["id"], e) not in done]
                outcomes += next(image_results)
            for engine, what, value in outcomes:
                if what == "unavailable":
                    unavailable.setdefault(engine, value)
                    continue
                if what == "failed":
                    failures[engine] = failures.get(engine, 0) + 1
                    if failures[engine] >= 3:                   # three pages: stop calling it for this book, and say so
                        unavailable.setdefault(engine, f"failed on {failures[engine]} pages, last error: {value}"[:400])
                    continue
                reading = value
                if what == "skipped" or reading is None:
                    continue                                    # e.g. pdftext on a scanned page: no reading to store
                raw_path = None
                if reading.raw is not None:
                    raw_path = f"{book_id}/{page['file_page']:05d}.{engine}.tsv"
                    (s.ocr_dir / raw_path).write_text(reading.raw, encoding="utf-8")
                low = sum(1 for w in reading.words if w.c < s.ocr_low_conf_word)
                execute(conn, """
                    INSERT INTO page_ocr (page_id, engine, text, avg_confidence, words_json, engine_version, lang,
                                          word_count, low_conf_words, raw_path)
                    VALUES (:p, :e, :t, :c, CAST(:w AS jsonb), :v, :l, :n, :low, :raw)
                    ON CONFLICT (page_id, engine) DO NOTHING""",
                        {"p": page["id"], "e": reading.engine, "t": reading.text, "c": reading.avg_confidence,
                         "w": json.dumps([w.as_json() for w in reading.words], ensure_ascii=False),
                         "v": reading.engine_version, "l": reading.lang, "n": len(reading.words), "low": low, "raw": raw_path})
                written[engine] += 1
    progress.tick(len(pages), len(pages))
    for engine, why in unavailable.items():
        raise_issue(conn, kind="ocr_engine_unavailable", severity="high", case_id=book["case_id"], book_id=book_id,
                    description=f"OCR engine '{engine}' could not run on this machine: {why}. Its reading is missing for this book.",
                    dedupe_key=f"ocr-unavailable:{book_id}:{engine}")
    _update_page_hashes(conn, book_id)
    single = _raise_single_reading(conn, book)
    return StageResult("ocr", {"engines": engines, "typed_pages_read_from_their_own_text": len(typed), "pages_read_side_by_side": workers, "readings_written": written, "engines_unavailable": unavailable,
                               "pages_with_fewer_than_two_readings": single},
                       warnings=[f"{e}: {w}" for e, w in unavailable.items()])


def _update_page_hashes(conn: Connection, book_id: int) -> None:
    """text_hash from the best reading; a page with no words in any reading is marked blank."""
    order = "ARRAY[" + ",".join(f"'{e}'" for e in READING_ORDER) + "]"     # static list, not user input
    best = rows(conn, f"""
        SELECT DISTINCT ON (p.id) p.id, o.text, p.ink_ratio, (SELECT coalesce(max(word_count), 0) FROM page_ocr x WHERE x.page_id = p.id) AS words
        FROM page p LEFT JOIN page_ocr o ON o.page_id = p.id
        WHERE p.book_id = :b ORDER BY p.id, array_position({order}, o.engine)""", {"b": book_id})
    for r in best:
        # blank = no words read AND almost no ink. A photograph or handwriting that no engine could read is NOT blank.
        blank = r["words"] == 0 and (r["ink_ratio"] is None or float(r["ink_ratio"]) < 0.002)
        execute(conn, "UPDATE page SET text_hash = :h, is_blank = :blank WHERE id = :id",
                {"h": None if blank else text_hash(r["text"] or ""), "blank": blank, "id": r["id"]})


def _raise_single_reading(conn: Connection, book: dict[str, Any]) -> int:
    lacking = rows(conn, """
        SELECT p.file_page, count(o.id) AS n FROM page p LEFT JOIN page_ocr o ON o.page_id = p.id
        WHERE p.book_id = :b AND NOT p.typed_text GROUP BY p.file_page HAVING count(o.id) < 2 ORDER BY p.file_page""", {"b": book["id"]})
    if lacking:
        pages = [r["file_page"] for r in lacking]
        total = scalar(conn, "SELECT count(*) FROM page WHERE book_id = :b", {"b": book["id"]})
        raise_issue(conn, kind="fewer_than_two_readings", severity="high", case_id=book["case_id"], book_id=book["id"],
                    description=f"{len(pages)} of {total} pages have fewer than two readings, so the two-engine "
                                f"comparison cannot check them (first pages: {pages[:15]}). Numbers on these pages are unchecked.",
                    details={"pages": pages}, dedupe_key=f"single-reading:{book['id']}:{len(pages)}")
    return len(lacking)
