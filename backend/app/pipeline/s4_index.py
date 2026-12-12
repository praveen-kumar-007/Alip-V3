"""Stage 4: the bundle index (architecture 9.3, part 1; prompts Step 9, item 1).

* Index rows are parsed from the page text with a row pattern (serial, particulars, page), not by a model.
* Each row is stored EXACTLY as read. Mapping the printed page to a file page is a separate step that
  never changes the row.
* A row resolves to a file page only when a page of the book carries that printed number. If none does,
  file_page stays empty and the anomaly says so: nothing is estimated.
* Anomalies recorded: duplicate serial, missing serial, row with no page, page out of order, not resolved.
* A book with no index writes nothing (Valsad CS 33/03); that is a finding of stage 7 (M09), not an error.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import Connection

from app.db.session import execute, rows
from app.domain.text import ascii_digits, norm_for_compare, paper_text
from app.pipeline.common import StageResult, get_book, lines_of, load_rules, page_texts, raise_issue

# serial, particulars, printed page (or a range) at the end of the line
_ROW = re.compile(r"^\s*([0-9]{1,3})\s*[.)\]:-]?\s+(.{3,}?)\s*[.\s·…_-]*\s+([0-9]{1,4})(?:\s*(?:-|–|to)\s*([0-9]{1,4}))?\s*$")
_ROW_NO_PAGE = re.compile(r"^\s*([0-9]{1,3})\s*[.)\]:-]\s+(\D.{3,})$")
MIN_ROWS_ON_A_PAGE = 4

# An index drawn as a TABLE with five columns: serial, description, date, page (from - to), number of pages.
#   "8. Carbon copies of the preliminary inspection report of the 28.4.2002 16 to 45 30"
# The last column is the check: it must equal (to - from + 1). A line that passes it is certainly a row of such a
# table, and its page is the FIRST number of the range, not the last number on the line (the first real index, of
# 209 rows, was read as nothing before this reader existed, and would otherwise have had its page counts as pages).
_DATE = r"[0-9]{1,2}\s?[./-]\s?[0-9]{1,2}\s?[./-]\s?[0-9]{2,4}"
_TABLE_ROW = re.compile(rf"^\s*([0-9]{{1,3}})\s*[.)]\s+(.+?)\s+(?:({_DATE})\s+)?([0-9]{{1,4}})(?:\s*(?:to|-|–)\s*([0-9]{{1,4}}))?\s+([0-9]{{1,3}})\s*$")
_NOT_A_ROW = re.compile(r"description of paper|^\s*sr\.?\s*$|^\s*no\.?\s*$|^\s*page number\b|^\s*(?:[0-9]\s*\.\s*){3,}$|^\s*[=\-_:. ]{4,}$", re.IGNORECASE)
_SIGN_OFF = re.compile(r"sd\s*/\s*-|^\s*date\s*:|^\s*\[[^\]]*\]\s*$|superintendent of police|investigating officer", re.IGNORECASE)


def parse_index_lines(lines: list[str]) -> list[dict[str, Any]]:
    """The index rows on one page, in order. A line that is not a row and follows one continues that row's
    description (a long description is written over two or three lines), until the page's sign-off. Pure."""
    out: list[dict[str, Any]] = []
    closed = False
    for ln in lines:
        norm = ascii_digits(ln)
        row = _table_row(norm, ln) or _parse(ln)
        if row:
            out.append(row)
            closed = False
            continue
        if _SIGN_OFF.search(ln):
            closed = True
        if out and not closed and not _NOT_A_ROW.search(ln) and len(ln.strip()) > 1:
            before = out[-1]["particulars"]
            glue = "" if before.endswith("-") else " "            # "Co-" + "operative": a word divided at the line's end
            out[-1]["particulars"] = f"{before}{glue}{ln.strip()}"[:1000]
            out[-1]["row_text"] = f"{out[-1]['row_text']}\n{ln}"[:2000]
    return out


def _table_row(norm: str, line: str) -> dict[str, Any] | None:
    m = _TABLE_ROW.match(norm)
    if not m:
        return None
    first, last, count = int(m.group(4)), int(m.group(5) or m.group(4)), int(m.group(6))
    if last < first or last - first + 1 != count:
        return None                                      # the check column does not agree: not a row of this kind of table
    return {"serial": m.group(1).lstrip("0") or "0", "particulars": m.group(2).strip(" .·…_"), "printed_raw": m.group(4),
            "printed_to": last, "pages_stated": count, "doc_date": m.group(3), "row_text": line}


def run(conn: Connection, book_id: int) -> StageResult:
    book = get_book(conn, book_id)
    execute(conn, "DELETE FROM document_index_item WHERE book_id = :b AND confirmed_by IS NULL", {"b": book_id})
    texts = page_texts(conn, book_id)
    index_cues = [norm_for_compare(c["text"]) for c in load_rules("segment_cues.yaml")["codes"]["M09"]["cues"]]
    printed_to_file: dict[int, list[int]] = {}
    for fp, info in texts.items():
        if info["printed_page"] is not None:
            printed_to_file.setdefault(info["printed_page"], []).append(fp)

    # An index is a table of numbers. One engine can misread the serial column of a page that another reads well
    # (seen on the first real run: Tesseract with four languages loaded read "1" as "-" and "3" as "WwW"). So each
    # page is parsed from EVERY reading, and the reading that yields the most rows with a page number is used.
    readings: dict[int, list[str]] = {}
    for r in rows(conn, """SELECT p.file_page, o.text FROM page p JOIN page_ocr o ON o.page_id = p.id
                           WHERE p.book_id = :b AND o.word_count > 0 ORDER BY p.file_page, o.engine""", {"b": book_id}):
        readings.setdefault(r["file_page"], []).append(r["text"])
    items: list[dict[str, Any]] = []
    in_index = as_table = False
    for fp in sorted(texts):
        best_lines: list[str] = lines_of(paper_text(texts[fp]["text"]))
        parsed: list[dict[str, Any]] = []
        for text in [texts[fp]["text"], *readings.get(fp, [])]:
            cand_lines = lines_of(paper_text(text))              # not the typed-copy banner, not the typist's notes
            cand = parse_index_lines(cand_lines)
            if len([p for p in cand if p["printed_raw"]]) > len([p for p in parsed if p["printed_raw"]]):
                best_lines, parsed = cand_lines, cand
        lines = best_lines
        head = norm_for_compare(" ".join(lines[:8]))
        spelt_out = re.sub(r"\b(\w) (?=\w\b)", r"\1", head)       # a heading typed with spaced letters: "I N D E X"
        heading = any(cue in head or cue in spelt_out for cue in index_cues) or "description of paper" in head
        # an index page has a heading, or continues an index from the page before; and it holds several rows
        with_page = len([p for p in parsed if p["printed_raw"]])
        # the first index page needs a heading and several rows; a page that CONTINUES the index may hold only one row.
        # An index drawn as a table continues only on a page that has a row of that table: the page after the first
        # real index was a form whose fields are numbered 1., 2., 3. and ten of them were taken as index rows.
        table_rows = len([p for p in parsed if p.get("pages_stated") is not None])
        continues = in_index and (table_rows >= 1 if as_table else with_page >= 1)
        if (heading and with_page >= MIN_ROWS_ON_A_PAGE) or continues:
            in_index = True
            as_table = as_table or table_rows >= MIN_ROWS_ON_A_PAGE
            items += [{**p, "index_file_page": fp} for p in parsed]
        else:
            in_index = as_table = False

    seen: dict[str, int] = {}
    last_page: int | None = None
    for it in items:
        notes = []
        serial = it["serial"]
        seen[serial] = seen.get(serial, 0) + 1
        if seen[serial] > 1:
            notes.append("duplicate serial")
        printed = int(it["printed_raw"]) if it["printed_raw"] else None
        file_page, resolved_by = None, None
        if printed is None:
            notes.append("row has no page")
        else:
            candidates = [c for c in printed_to_file.get(printed, []) if c > it["index_file_page"]] or printed_to_file.get(printed, [])
            if len(candidates) == 1:
                file_page, resolved_by = candidates[0], "printed_number"
            elif len(candidates) > 1:
                notes.append(f"printed page {printed} appears on file pages {candidates}: not resolved")
            else:
                notes.append(f"no page of this book is printed {printed}: not resolved")
            if last_page is not None and printed < last_page:
                notes.append("page out of order")
            last_page = printed
        execute(conn, """
            INSERT INTO document_index_item (book_id, serial_no, particulars, printed_page, file_page, anomaly,
                                             index_file_page, row_text, printed_page_raw, resolved_by, suggested_by,
                                             printed_page_to, pages_stated, doc_date_as_written)
            VALUES (:b, :s, :p, :pp, :fp, :a, :ifp, :row, :raw, :rb, 'rule:index_row', :to, :n, :d)""",
                {"b": book_id, "s": serial, "p": it["particulars"], "pp": printed, "fp": file_page,
                 "a": "; ".join(notes) or None, "ifp": it["index_file_page"], "row": it["row_text"],
                 "raw": it["printed_raw"], "rb": resolved_by, "to": it.get("printed_to"), "n": it.get("pages_stated"),
                 "d": it.get("doc_date")})

    numbers = sorted({int(s) for s in seen if s.isdigit()})
    missing = [n for n in range(numbers[0], numbers[-1] + 1) if n not in set(numbers)] if numbers else []
    duplicates = sorted(s for s, n in seen.items() if n > 1)
    with_anomaly = rows(conn, "SELECT serial_no, anomaly, index_file_page FROM document_index_item WHERE book_id = :b AND anomaly IS NOT NULL", {"b": book_id})
    if items and (missing or duplicates or with_anomaly):
        parts = []
        if duplicates:
            parts.append(f"serials repeated: {', '.join(duplicates)}")
        if missing:
            parts.append(f"serials absent: {', '.join(map(str, missing[:30]))}")
        no_page = [r["serial_no"] for r in with_anomaly if "no page" in r["anomaly"]]
        if no_page:
            parts.append(f"rows without a page: {', '.join(no_page[:30])}")
        unresolved = [r["serial_no"] for r in with_anomaly if "not resolved" in r["anomaly"]]
        if unresolved:
            parts.append(f"{len(unresolved)} rows not resolved to a file page")
        raise_issue(conn, kind="index_anomaly", severity="normal", case_id=book["case_id"], book_id=book_id,
                    description="Index of the bundle (file pages "
                                f"{min(i['index_file_page'] for i in items)}-{max(i['index_file_page'] for i in items)}): "
                                + "; ".join(parts) + ".",
                    details={"duplicate_serials": duplicates, "missing_serials": missing},
                    dedupe_key=f"index-anomaly:{book_id}:{len(items)}:{len(duplicates)}:{len(missing)}:{len(with_anomaly)}")
    return StageResult("index", {"rows": len(items), "index_pages": sorted({i["index_file_page"] for i in items}),
                                 "duplicate_serials": duplicates, "missing_serials": missing,
                                 "rows_with_anomaly": len(with_anomaly)})


def _parse(line: str) -> dict[str, Any] | None:
    norm = ascii_digits(line)
    m = _ROW.match(norm)
    if m:
        return {"serial": m.group(1).lstrip("0") or "0", "particulars": m.group(2).strip(" .·…_-"),
                "printed_raw": m.group(3), "row_text": line}
    m = _ROW_NO_PAGE.match(norm)
    if m:
        return {"serial": m.group(1).lstrip("0") or "0", "particulars": m.group(2).strip(), "printed_raw": None, "row_text": line}
    return None
