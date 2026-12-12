"""Stage 6: repeated pages are LINKED, never deleted (architecture 9.5; prompts Step 10).

  exact  the same image hash or the same text hash           -> link to the first occurrence
  near   text similarity at or above the threshold           -> link, and an issue showing how close

Searched inside the book and across every book of the same case. The first occurrence is the page with
the lowest (book id, file page). No page row is removed, hidden or changed, and a duplicate link never
replaces coverage: the repeated page still needs its own span.

The near threshold starts at 0.90 because the specification suggests it; the specification also says
that number is a guess. scripts/duplicate_threshold_table.py prints pairs-found per threshold so the user
can fix the value from real pages.
"""

from __future__ import annotations

from typing import Any

from rapidfuzz import fuzz
from sqlalchemy import Connection

from app.config import get_settings
from app.db.session import execute, rows
from app.domain.text import norm_for_compare
from app.pipeline.common import READING_ORDER, StageResult, get_book, raise_issue

MIN_CHARS_FOR_NEAR = 200      # very short pages (a stamp, a heading) look alike without being copies


def run(conn: Connection, book_id: int) -> StageResult:
    s = get_settings()
    book = get_book(conn, book_id)
    execute(conn, "DELETE FROM page_duplicate d USING page p WHERE d.page_id = p.id AND p.book_id = :b", {"b": book_id})
    order = "ARRAY[" + ",".join(f"'{e}'" for e in READING_ORDER) + "]"
    pages = rows(conn, f"""
        SELECT DISTINCT ON (p.id) p.id, p.book_id, p.file_page, p.image_hash, p.text_hash, p.is_blank, o.text, o.engine
        FROM page p JOIN book b ON b.id = p.book_id LEFT JOIN page_ocr o ON o.page_id = p.id
        WHERE b.case_id = :c ORDER BY p.id, array_position({order}, o.engine)""", {"c": book["case_id"]})
    pages.sort(key=lambda p: (p["book_id"], p["file_page"]))
    for p in pages:
        p["norm"] = norm_for_compare(p["text"] or "")
    mine = [p for p in pages if p["book_id"] == book_id and not p["is_blank"]]
    by_image: dict[str, dict[str, Any]] = {}
    by_text: dict[str, dict[str, Any]] = {}
    for p in pages:                                             # first occurrence wins
        if p["is_blank"]:
            continue
        if p["image_hash"]:
            by_image.setdefault(p["image_hash"], p)
        if p["text_hash"]:
            by_text.setdefault(p["text_hash"], p)
    exact = near = 0
    for p in mine:
        first = by_image.get(p["image_hash"] or "") if p["image_hash"] else None
        method = "image_hash"
        if first is None or first["id"] == p["id"]:
            first, method = (by_text.get(p["text_hash"] or "") if p["text_hash"] else None), "text_hash"
        if first is not None and first["id"] != p["id"]:
            _link(conn, p, first, "exact", 1.0, method)
            exact += 1
            continue
        if len(p["norm"]) < MIN_CHARS_FOR_NEAR:
            continue
        best, best_score = None, s.near_duplicate_threshold * 100
        for q in pages:
            if (q["book_id"], q["file_page"]) >= (p["book_id"], p["file_page"]):
                break                                   # sorted: only EARLIER pages can be the first occurrence
            if q["is_blank"] or not 0.8 <= len(q["norm"]) / len(p["norm"]) <= 1.25:
                continue
            score = fuzz.ratio(p["norm"], q["norm"], score_cutoff=best_score)
            if score and score >= best_score:
                best, best_score = q, score
        if best is not None:
            _link(conn, p, best, "near", best_score / 100, "text_similarity")
            near += 1
            raise_issue(conn, kind="near_duplicate", severity="normal", case_id=book["case_id"], book_id=book_id, page_id=p["id"],
                        description=f"File page {p['file_page']} of this book is {best_score:.0f}% the same text as "
                                    f"book {best['book_id']} file page {best['file_page']}. Both pages are kept. If the "
                                    "difference is added rows (an extra accused, a section), record it as a change of the report.",
                        details={"page": p["file_page"], "original_book": best["book_id"], "original_page": best["file_page"],
                                 "similarity": round(best_score / 100, 4), "engine": p["engine"]},
                        dedupe_key=f"near-dup:{p['id']}:{best['id']}")
    return StageResult("duplicates", {"exact": exact, "near": near, "threshold": s.near_duplicate_threshold,
                                      "pages_checked": len(mine), "pages_deleted": 0})


def _link(conn: Connection, page: dict[str, Any], original: dict[str, Any], kind: str, similarity: float, method: str) -> None:
    execute(conn, """INSERT INTO page_duplicate (page_id, original_page_id, kind, similarity, text_engine, method)
                     VALUES (:p, :o, :k, :s, :e, :m) ON CONFLICT (page_id, original_page_id) DO NOTHING""",
            {"p": page["id"], "o": original["id"], "k": kind, "s": round(similarity * 100, 2), "e": page["engine"], "m": method})
