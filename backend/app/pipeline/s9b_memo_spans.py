"""One panchnama = one M23 span (user's instruction of 2 December 2026, D-29). Rules only: no model is called.

The segment stage labels a book page by page, so a panchnama of twelve pages came out as several M22 / M23 pieces
with, here and there, a page under another code. The seizure reader (s9_seizure) already knows where each memo
begins and ends. This stage makes the spans say the same:

  * every memo gets ONE span, code M23, over all its pages. The piece the memo already rests on is widened; what
    rested on the other pieces (values, issues, reviews, the record of what a model has read) is moved to it and the
    pieces are removed. Nothing is read again, so nothing is paid for again;
  * a memo whose own heading says "search" also gets an M22 span over the same pages, as a CHILD of the M23 span,
    so the status of M22 keeps its proof. A child span is never read by itself;
  * a page of the index that carries another label becomes M09;
  * a page of the property list of the charge-sheet form that was labelled as a panchnama (its lines say
    "Seizure Memo No. 5, muddemal at Sr. Nos. ...") becomes M02, the form it is part of (M10 is a column of that form).

Running it twice changes nothing the second time. A book that is finished is not touched (the database refuses).
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from app.db.session import execute, one, rows
from app.pipeline import s7_segments, s9_memos
from app.pipeline.common import StageResult, get_book, page_texts

LEAVE = ("X02", "X03")                 # a blank page, a duplicate page: links, not papers; they stay as they are
PANCHNAMA_LIKE = ("M22", "M23", "M25", "M26")
# a line of the property list of the form: it REFERS to a memo and its serial numbers, it is not the memo
_PROPERTY_LINE = re.compile(r"seizure\s+memo\s+no\.?\s*\[?\s*[0-9]{1,3}\s*\]?\s*,\s*(?:seized\s+)?(?:muddemal\s+)?(?:at\s+)?(?:sr\.?\s*nos?\b|[0-9]+\s+documents?)",
                            re.IGNORECASE)


def is_property_list_page(text: str) -> bool:
    """Pure: does this page read as the property list of the charge-sheet form?"""
    lines = s9_memos.page_lines(text)
    return s9_memos.other_paper(lines) or any(_PROPERTY_LINE.search(ln) for ln in lines)


def _referrers(conn: Connection) -> list[tuple[str, str]]:
    """Every (table, column) that points at a span, asked of the database so that a table added later is not missed."""
    return [(r["tbl"], r["col"]) for r in rows(conn, """
        SELECT cl.relname AS tbl, a.attname AS col FROM pg_constraint c JOIN pg_class cl ON cl.oid = c.conrelid
        JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
        WHERE c.contype = 'f' AND c.confrelid = 'segment_span'::regclass AND array_length(c.conkey, 1) = 1 ORDER BY 1, 2""")]


def _fold(conn: Connection, refs: list[tuple[str, str]], piece: int, keep: int) -> bool:
    """Move what rests on one piece to the memo's span and remove the piece. If the database refuses (a rule of a
    table forbids two such rows on one span), the piece stays, as a child of the memo's span. True if removed."""
    try:
        with conn.begin_nested():
            for table, column in refs:
                execute(conn, f"UPDATE {table} SET {column} = :k WHERE {column} = :p", {"k": keep, "p": piece})
            execute(conn, "DELETE FROM segment_span WHERE id = :p", {"p": piece})
        return True
    except DBAPIError:
        execute(conn, "UPDATE segment_span SET parent_span_id = :k, code = 'M23' WHERE id = :p AND id <> :k", {"k": keep, "p": piece})
        return False


def run(conn: Connection, book_id: int) -> StageResult:
    book = get_book(conn, book_id)
    refs = _referrers(conn)
    texts = page_texts(conn, book_id)
    stats: dict[str, Any] = {"memos": 0, "memos_already_one_span": 0, "memos_made_one_span": 0, "pieces_folded": 0, "pieces_kept_as_children": 0,
                             "spans_partly_outside_left": 0, "search_spans_added": 0, "index_pages_relabelled": 0, "property_list_pages_relabelled": 0}
    memos = rows(conn, """SELECT id, memo_no, memo_type, start_page, end_page, span_id, evidence_text FROM seizure
                          WHERE book_id = :b AND start_page IS NOT NULL AND end_page IS NOT NULL ORDER BY start_page, id""", {"b": book_id})
    for m in memos:
        stats["memos"] += 1
        s, e = m["start_page"], m["end_page"]
        pieces = rows(conn, """SELECT * FROM segment_span WHERE book_id = :b AND parent_span_id IS NULL AND start_page >= :s AND end_page <= :e
                                 AND NOT (code = ANY(:leave)) ORDER BY start_page, id""", {"b": book_id, "s": s, "e": e, "leave": list(LEAVE)})
        stats["spans_partly_outside_left"] += len(rows(conn, """
            SELECT 1 AS x FROM segment_span WHERE book_id = :b AND parent_span_id IS NULL AND start_page <= :e AND end_page >= :s
              AND NOT (start_page >= :s AND end_page <= :e) AND NOT (code = ANY(:leave))""", {"b": book_id, "s": s, "e": e, "leave": list(LEAVE)}))
        if not pieces:
            continue                                               # no span on the memo's pages: nothing to rest a span's report on
        keep = next((p for p in pieces if p["id"] == m["span_id"]), pieces[0])
        others = [p for p in pieces if p["id"] != keep["id"]]
        if keep["code"] == "M24" and not others:                  # specimen signatures taken and sealed: seized, but the paper keeps its own name
            stats["memos_already_one_span"] += 1
            continue
        if not others and (keep["code"], keep["start_page"], keep["end_page"]) == ("M23", s, e):
            stats["memos_already_one_span"] += 1
        else:
            everyone_confirmed = all(p["confirmed_by"] for p in pieces)
            execute(conn, """UPDATE segment_span SET code = 'M23', start_page = :s, end_page = :e, rule_name = 'memo_span',
                                    note = :n, confirmed_by = CASE WHEN CAST(:all AS boolean) THEN confirmed_by END,
                                    confirmed_at = CASE WHEN CAST(:all AS boolean) THEN confirmed_at END
                             WHERE id = :id""",
                    {"s": s, "e": e, "id": keep["id"], "all": everyone_confirmed,
                     "n": f"the whole of {m['memo_type'] or 'seizure memo'} {m['memo_no']}: one panchnama, one span"
                          + (f" (joined from {len(pieces)} pieces)" if others else "")})
            for p in others:
                if _fold(conn, refs, p["id"], keep["id"]):
                    stats["pieces_folded"] += 1
                else:
                    stats["pieces_kept_as_children"] += 1
            stats["memos_made_one_span"] += 1
        execute(conn, "UPDATE seizure SET span_id = :k, source_code = 'M23' WHERE id = :id AND (span_id IS DISTINCT FROM :k OR source_code IS DISTINCT FROM 'M23')",
                {"k": keep["id"], "id": m["id"]})
        if re.search(r"search", m["memo_type"] or "", re.IGNORECASE) and not one(
                conn, "SELECT 1 AS x FROM segment_span WHERE parent_span_id = :k AND code = 'M22'", {"k": keep["id"]}):
            execute(conn, """INSERT INTO segment_span (charge_sheet_id, book_id, code, start_page, end_page, parent_span_id, suggested_by, rule_name,
                                                       evidence_page, evidence_text, note)
                             VALUES (:cs, :b, 'M22', :s, :e, :k, 'rule:memo_span', 'search_and_seizure_in_one_paper', :s, :ev,
                                     'the heading of this panchnama says it is also the search: the same pages as its M23 span')""",
                    {"cs": keep["charge_sheet_id"], "b": book_id, "s": s, "e": e, "k": keep["id"], "ev": (m["evidence_text"] or "")[:500] or None})
            stats["search_spans_added"] += 1

    # pages of the index under another label
    index_pages = sorted({r["index_file_page"] for r in rows(conn, "SELECT DISTINCT index_file_page FROM document_index_item WHERE book_id = :b", {"b": book_id})})
    if index_pages:
        stats["index_pages_relabelled"] = execute(conn, """
            UPDATE segment_span SET code = 'M09', rule_name = 'index_page', note = 'a page of the index (list of documents); it was labelled ' || code
            WHERE book_id = :b AND parent_span_id IS NULL AND code <> 'M09' AND NOT (code = ANY(:leave)) AND charge_sheet_id IS NOT NULL
              AND start_page = ANY(:p) AND end_page = ANY(:p)""", {"b": book_id, "p": index_pages, "leave": list(LEAVE)})

    # pages of the property list of the form, labelled as a panchnama: outside every memo, in the order of the pages,
    # a page that reads as the list, and the pages that follow it until a page that is something else
    stray = rows(conn, """SELECT sp.id, sp.code, sp.start_page, sp.end_page FROM segment_span sp
                          WHERE sp.book_id = :b AND sp.parent_span_id IS NULL AND sp.code = ANY(:codes) AND sp.charge_sheet_id IS NOT NULL
                            AND NOT EXISTS (SELECT 1 FROM seizure sz WHERE sz.book_id = sp.book_id AND sp.start_page <= sz.end_page AND sp.end_page >= sz.start_page)
                          ORDER BY sp.start_page, sp.id""", {"b": book_id, "codes": list(PANCHNAMA_LIKE)})
    last_list_page = None
    for sp in stray:
        fps = range(sp["start_page"], sp["end_page"] + 1)
        reads_as_list = all(is_property_list_page(texts.get(fp, {}).get("text", "")) for fp in fps)
        follows = last_list_page is not None and sp["start_page"] == last_list_page + 1 and sp["start_page"] == sp["end_page"] \
            and s9_memos.memo_heading(s9_memos.page_lines(texts.get(sp["start_page"], {}).get("text", ""))) is None
        if not (reads_as_list or follows):
            last_list_page = None
            continue
        execute(conn, """UPDATE segment_span SET code = 'M02', rule_name = 'property_list_of_the_form',
                                note = 'a page of the property list of the charge-sheet form (it refers to the seizure memos; it is not one); it was labelled ' || code
                         WHERE id = :id""", {"id": sp["id"]})
        stats["property_list_pages_relabelled"] += len(fps)
        last_list_page = sp["end_page"]

    s7_segments.suggest_statuses(conn, book["case_id"])           # the status board follows the spans
    read = rows(conn, """SELECT sz.memo_no FROM seizure sz WHERE sz.book_id = :b AND sz.span_id IS NOT NULL AND EXISTS (SELECT 1 FROM llm_call c WHERE c.book_id = :b)
                           AND NOT EXISTS (SELECT 1 FROM llm_call c WHERE c.span_id = sz.span_id AND c.error IS NULL)""", {"b": book_id})
    stats["memos_whose_span_no_model_has_read"] = [r["memo_no"] for r in read]
    return StageResult("memo_spans", stats)
