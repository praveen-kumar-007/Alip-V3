"""Stage 3: compare the two readings of every page and raise what differs (architecture 6.2, 9.2; Step 7).

* Words are aligned by their position on the page.
* Every difference is stored in ocr_disagreement with both readings and the box.
* A difference that involves a digit ALWAYS gets an issue first, then the disagreement row that points to
  it. The database refuses a digit disagreement without an issue (core CHECK); this code satisfies the
  rule, it does not work around it.
* A page whose share of agreeing words is below the "poor page" threshold gets an issue.
* The original OCR rows are never changed. A person's choice is stored on the disagreement row.

Idempotent: on a re-run the stage removes only disagreements nobody has decided, with their still-open
issues, and writes them again. Decided rows are kept.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection

from app.config import get_settings
from app.db.session import execute, one, rows
from app.pipeline import progress
from app.pipeline.common import StageResult, get_book, raise_issue
from app.pipeline.ocr.align import compare_readings
from app.pipeline.ocr.engines import Word

MAX_ROWS_PER_PAGE = 400        # a ruined page would otherwise write thousands of rows; it gets a poor-page issue instead


def run(conn: Connection, book_id: int) -> StageResult:
    s = get_settings()
    book = get_book(conn, book_id)
    execute(conn, """
        WITH gone AS (
          DELETE FROM ocr_disagreement d USING page p
          WHERE d.page_id = p.id AND p.book_id = :b AND d.chosen_reading IS NULL RETURNING d.issue_id)
        DELETE FROM issue i USING gone WHERE i.id = gone.issue_id AND i.status = 'open'""", {"b": book_id})
    # A typed page is not compared (D-19): its text is exact, so every difference would be an OCR mistake reported as
    # a doubt about the page. What an earlier run raised on such a page and nobody has decided goes with it.
    execute(conn, """DELETE FROM issue i USING page p WHERE i.page_id = p.id AND p.book_id = :b AND p.typed_text
                     AND i.kind = 'poor_page' AND i.status = 'open'""", {"b": book_id})
    typed = one(conn, "SELECT count(*) AS n FROM page WHERE book_id = :b AND typed_text", {"b": book_id})
    readings = rows(conn, """
        SELECT p.id AS page_id, p.file_page, o.engine, o.words_json
        FROM page p JOIN page_ocr o ON o.page_id = p.id
        WHERE p.book_id = :b AND o.engine <> 'claude' AND NOT p.typed_text ORDER BY p.file_page""", {"b": book_id})
    by_page: dict[int, list[dict[str, Any]]] = {}
    for r in readings:
        by_page.setdefault(r["page_id"], []).append(r)
    order = {e: i for i, e in enumerate(s.ocr_engines)}
    totals = {"pages_compared": 0, "aligned": 0, "agreeing": 0, "digit_pairs": 0, "digit_agreeing": 0,
              "disagreements": 0, "digit_disagreements": 0, "poor_pages": 0}
    for n, (page_id, rs) in enumerate(by_page.items()):
        progress.tick(n, len(by_page))
        if len(rs) < 2:
            continue
        rs.sort(key=lambda r: order.get(r["engine"], 99))
        first, second = rs[0], rs[1]
        cmp = compare_readings(_words(first["words_json"]), _words(second["words_json"]), s.ocr_box_overlap)
        totals["pages_compared"] += 1
        for k in ("aligned", "agreeing", "digit_pairs", "digit_agreeing"):
            totals[k] += getattr(cmp, k)
        file_page = first["file_page"]
        kept = sorted(cmp.disagreements, key=lambda d: not d.is_digit)[:MAX_ROWS_PER_PAGE]   # digits first
        for d in kept:
            already = one(conn, """SELECT id FROM ocr_disagreement WHERE page_id = :p AND word_box = :box
                                   AND reading_1 = :r1 AND reading_2 = :r2""",
                          {"p": page_id, "box": d.box, "r1": d.reading_1, "r2": d.reading_2})
            if already:
                continue                                         # a person already decided this one
            issue_id = None
            if d.is_digit:
                issue_id = raise_issue(
                    conn, kind="ocr_digit_disagreement", severity="high", case_id=book["case_id"], book_id=book_id,
                    page_id=page_id,
                    description=f"File page {file_page}: the two readings differ on a number: "
                                f"{first['engine']} read “{d.reading_1 or '(nothing)'}”, {second['engine']} read "
                                f"“{d.reading_2 or '(nothing)'}”. Look at the page image and choose.",
                    details={"box": d.box, "reading_1": d.reading_1, "reading_2": d.reading_2,
                             "engine_1": first["engine"], "engine_2": second["engine"], "file_page": file_page},
                    dedupe_key=f"ocr-digit:{page_id}:{d.box}:{d.reading_1}:{d.reading_2}")
                totals["digit_disagreements"] += 1
            execute(conn, """INSERT INTO ocr_disagreement (page_id, word_box, reading_1, reading_2, is_digit, issue_id, engine_1, engine_2)
                             VALUES (:p, :box, :r1, :r2, :digit, :issue, :e1, :e2)""",
                    {"p": page_id, "box": d.box, "r1": d.reading_1, "r2": d.reading_2, "digit": d.is_digit,
                     "issue": issue_id, "e1": first["engine"], "e2": second["engine"]})
            totals["disagreements"] += 1
        agreement = cmp.word_agreement
        if agreement is not None and agreement < s.ocr_poor_page_agreement:
            totals["poor_pages"] += 1
            raise_issue(conn, kind="poor_page", severity="normal", case_id=book["case_id"], book_id=book_id, page_id=page_id,
                        description=f"File page {file_page}: only {agreement:.0%} of the words agree between "
                                    f"{first['engine']} and {second['engine']} (threshold {s.ocr_poor_page_agreement:.0%}). "
                                    "Treat every value from this page as unverified until a person has read it.",
                        details={"file_page": file_page, "agreement": round(agreement, 4), "aligned": cmp.aligned,
                                 "only_in_1": cmp.only_in_1, "only_in_2": cmp.only_in_2,
                                 "not_listed": max(len(cmp.disagreements) - MAX_ROWS_PER_PAGE, 0)},
                        dedupe_key=f"poor-page:{page_id}")
    stats: dict[str, Any] = {**totals, "typed_pages_not_compared": typed["n"] if typed else 0}
    stats["word_agreement"] = round(totals["agreeing"] / totals["aligned"], 4) if totals["aligned"] else None
    stats["digit_agreement"] = round(totals["digit_agreeing"] / totals["digit_pairs"], 4) if totals["digit_pairs"] else None
    return StageResult("compare", stats)


def _words(words_json: list[dict[str, Any]]) -> list[Word]:
    return [Word(w["t"], w.get("c", 0.0), w["x"], w["y"], w["w"], w["h"], w.get("line", 0), w.get("block", 0)) for w in words_json]
