"""The completeness ledger of a case: what was read, labelled and taken from every file, and exactly what was NOT.

Why (the user's instruction of 2 December 2026): "if we upload any charge sheet it should be analysed ... without
intervention ... nothing should be missed and all should be covered". A pipeline cannot promise that it missed nothing;
it can count, for every page and every paper, what it did, and LIST what it did not do. This module is that list. Every
number is a count of rows in the database at the moment it is asked for; nothing is estimated and no model is called.

A case is `complete` only when every list below is empty:

  pages_without_text       pages that are not blank and from which no reader got any text
  pages_without_label      pages no label covers, and pages still unclassified (X99)
  papers_nothing_read      papers of a part the system reads (a statement, a panchnama, a document ...) from which
                           neither the rules nor the language model took a single value
  model_not_done           papers the language model failed on, or never reached, while it is switched on
  memos_without_articles   seizure memos with no article read
  index_not_located        lines of the police index that were not located among the pages
  waiting_for_a_person     labels and issues where a check found something against the machine's result (D-31)
  jobs_not_finished        jobs that failed, or are still queued or running

`complete` says the machine did everything it is built to do and found nothing against it. It does not say every value
is right: see docs/DECISIONS.md, D-31, on what the checks can and cannot catch.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection

from app import llm
from app.db.session import one, rows
from app.pipeline.s8_extract import EXTRACTION_TABLES, EXTRACTORS, duplicate_only_spans
from app.pipeline.s8b_llm import TABLES_FOR_CODE

LIST_LIMIT = 200                      # each list is cut here; its true length is always given beside it
# Parts whose papers are read into the tables (by a rule, by the model, or both), and the seizure memos and index.
READ_CODES = sorted(set(TABLES_FOR_CODE) | set(EXTRACTORS))


def _rows_per_span(conn: Connection, book_id: int) -> dict[int, int]:
    """span -> how many values rest on it: extracted rows, header fields, seizure memos and their articles, supplied
    papers, index lines."""
    parts = [f"SELECT span_id, count(*) AS n FROM {t} WHERE book_id = :b AND superseded_by IS NULL AND span_id IS NOT NULL GROUP BY span_id"
             for t in EXTRACTION_TABLES]
    parts += ["SELECT span_id, count(*) AS n FROM fact_source WHERE book_id = :b AND span_id IS NOT NULL GROUP BY span_id",
              "SELECT span_id, count(*) AS n FROM seizure WHERE book_id = :b AND span_id IS NOT NULL GROUP BY span_id",
              "SELECT span_id, count(*) AS n FROM seized_item WHERE book_id = :b AND span_id IS NOT NULL GROUP BY span_id"]
    out: dict[int, int] = {}
    for r in rows(conn, " UNION ALL ".join(parts), {"b": book_id}):
        out[r["span_id"]] = out.get(r["span_id"], 0) + int(r["n"])
    return out


def _rows_per_page(conn: Connection, book_id: int) -> dict[int, int]:
    parts = [f"SELECT page_ref, count(*) AS n FROM {t} WHERE book_id = :b AND superseded_by IS NULL AND page_ref IS NOT NULL GROUP BY page_ref"
             for t in EXTRACTION_TABLES]
    parts += ["SELECT page_ref, count(*) AS n FROM fact_source WHERE book_id = :b AND page_ref IS NOT NULL GROUP BY page_ref",
              "SELECT page_ref, count(*) AS n FROM seized_item WHERE book_id = :b AND page_ref IS NOT NULL GROUP BY page_ref",
              "SELECT index_file_page AS page_ref, count(*) AS n FROM document_index_item WHERE book_id = :b AND index_file_page IS NOT NULL GROUP BY 1"]
    out: dict[int, int] = {}
    for r in rows(conn, " UNION ALL ".join(parts), {"b": book_id}):
        out[r["page_ref"]] = out.get(r["page_ref"], 0) + int(r["n"])
    return out


def _cut(items: list[Any]) -> dict[str, Any]:
    return {"count": len(items), "shown": items[:LIST_LIMIT], "cut_at": LIST_LIMIT if len(items) > LIST_LIMIT else None}


def book_ledger(conn: Connection, book_id: int) -> dict[str, Any]:
    book = one(conn, "SELECT id, case_id, kind, file_name, page_count, state FROM book WHERE id = :b", {"b": book_id})
    if book is None:
        raise LookupError(f"book {book_id} does not exist")
    pages = rows(conn, """
        SELECT p.file_page, p.is_blank,
               EXISTS (SELECT 1 FROM page_ocr o WHERE o.page_id = p.id AND length(btrim(coalesce(o.text, ''))) > 0) AS has_text,
               EXISTS (SELECT 1 FROM page_duplicate d WHERE d.page_id = p.id AND d.kind = 'exact') AS exact_copy
        FROM page p WHERE p.book_id = :b ORDER BY p.file_page""", {"b": book_id})
    spans = rows(conn, """SELECT s.id, s.code, s.start_page, s.end_page, c.name AS code_name, r.review_state
                          FROM segment_span s JOIN segment_code c ON c.code = s.code JOIN v_span_review r ON r.span_id = s.id
                          WHERE s.book_id = :b AND s.parent_span_id IS NULL ORDER BY s.start_page, s.id""", {"b": book_id})
    covered: dict[int, list[dict[str, Any]]] = {}
    for s in spans:
        for fp in range(s["start_page"], s["end_page"] + 1):
            covered.setdefault(fp, []).append(s)
    taken = _rows_per_span(conn, book_id)
    copies = duplicate_only_spans(conn, book_id, spans)
    calls = rows(conn, """SELECT DISTINCT ON (span_id, purpose) span_id, purpose, error FROM llm_call
                          WHERE book_id = :b AND span_id IS NOT NULL ORDER BY span_id, purpose, id DESC""", {"b": book_id})
    last_call = {(c["span_id"], c["purpose"]): c["error"] for c in calls}
    model_on = llm.enabled()

    def where(s: dict[str, Any]) -> str:
        return f"p. {s['start_page']}" if s["start_page"] == s["end_page"] else f"pp. {s['start_page']}-{s['end_page']}"

    papers = [s for s in spans if s["code"] in READ_CODES]
    nothing, model_not_done = [], []
    for s in papers:
        if s["id"] in copies:
            continue                                              # an exact copy of an earlier paper: read where it first appears
        row = {"span_id": s["id"], "code": s["code"], "part": s["code_name"], "pages": where(s), "first_page": s["start_page"]}
        if not taken.get(s["id"]):
            nothing.append(row)
        if model_on and s["code"] in TABLES_FOR_CODE:
            err = last_call.get((s["id"], "extract_parts"), "never")
            if err == "never":
                model_not_done.append({**row, "why": "the language model has not read this paper"})
            elif err:
                model_not_done.append({**row, "why": f"the language model failed on it: {err[:200]}"})
    no_text = [p["file_page"] for p in pages if not p["has_text"] and not p["is_blank"]]
    no_label = [p["file_page"] for p in pages if not [s for s in covered.get(p["file_page"], []) if s["code"] != "X99"]]
    by_code: dict[str, int] = {}
    for s in spans:
        by_code[s["code"]] = by_code.get(s["code"], 0) + 1
    states = {k: len([s for s in spans if s["review_state"] == k]) for k in ("confirmed", "auto", "needs_person")}
    return {
        "book_id": book_id, "file_name": book["file_name"], "kind": book["kind"], "state": book["state"],
        "pages": {"in_file": book["page_count"], "rows": len(pages), "with_text": len([p for p in pages if p["has_text"]]),
                  "blank": len([p for p in pages if p["is_blank"]]), "exact_copies": len([p for p in pages if p["exact_copy"]]),
                  "labelled": len(pages) - len(no_label)},
        "labels": {"total": len(spans), "by_part": dict(sorted(by_code.items())), **states},
        "papers": {"of_parts_that_are_read": len(papers), "exact_copies_not_read_twice": len([s for s in papers if s["id"] in copies]),
                   "with_values": len([s for s in papers if taken.get(s["id"]) and s["id"] not in copies]),
                   "values_taken": sum(taken.get(s["id"], 0) for s in papers)},
        "language_model": {"on": model_on, "papers_read": len([1 for (_sid, purpose), err in last_call.items() if purpose == "extract_parts" and not err])},
        "not_covered": {"pages_without_text": _cut(no_text), "pages_without_label": _cut(no_label), "papers_nothing_read": _cut(nothing),
                        "model_not_done": _cut(model_not_done)},
    }


def page_ledger(conn: Connection, book_id: int) -> list[dict[str, Any]]:
    """One row per page of a file: was it read, what is it labelled, how many values cite it. For the question
    "what happened to file page N?"."""
    per_page = _rows_per_page(conn, book_id)
    out = rows(conn, """
        SELECT p.file_page, p.is_blank,
               (SELECT string_agg(DISTINCT o.engine, ', ') FROM page_ocr o WHERE o.page_id = p.id AND length(btrim(coalesce(o.text, ''))) > 0) AS read_by,
               EXISTS (SELECT 1 FROM page_duplicate d WHERE d.page_id = p.id AND d.kind = 'exact') AS exact_copy,
               (SELECT json_agg(json_build_object('code', s.code, 'state', r.review_state, 'pages', s.start_page || '-' || s.end_page) ORDER BY s.id)
                  FROM segment_span s JOIN v_span_review r ON r.span_id = s.id
                  WHERE s.book_id = p.book_id AND s.parent_span_id IS NULL AND p.file_page BETWEEN s.start_page AND s.end_page) AS labels
        FROM page p WHERE p.book_id = :b ORDER BY p.file_page""", {"b": book_id})
    for r in out:
        r["values_citing_this_page"] = per_page.get(r["file_page"], 0)
    return out


def case_completeness(conn: Connection, case_id: int) -> dict[str, Any]:
    books = [book_ledger(conn, b["id"]) for b in rows(conn, "SELECT id FROM book WHERE case_id = :c ORDER BY id", {"c": case_id})]
    idx = one(conn, """SELECT count(*) AS lines, count(*) FILTER (WHERE d.found_result = 'FOUND') AS found,
                              count(*) FILTER (WHERE d.found_result = 'PROBABLE') AS probable,
                              count(*) FILTER (WHERE d.found_result IS DISTINCT FROM 'FOUND' AND d.found_result IS DISTINCT FROM 'PROBABLE') AS not_located
                       FROM document_index_item d JOIN book b ON b.id = d.book_id WHERE b.case_id = :c""", {"c": case_id}) or {}
    not_located = rows(conn, """SELECT d.serial_no, left(d.particulars, 160) AS particulars, d.printed_page AS from_sheet, d.printed_page_to AS to_sheet
                                FROM document_index_item d JOIN book b ON b.id = d.book_id
                                WHERE b.case_id = :c AND d.found_result IS DISTINCT FROM 'FOUND' AND d.found_result IS DISTINCT FROM 'PROBABLE'
                                ORDER BY d.id""", {"c": case_id})
    memos = one(conn, """SELECT count(*) AS memos, (SELECT count(*) FROM seized_item si JOIN seizure z ON z.id = si.seizure_id WHERE z.case_id = :c) AS articles
                         FROM seizure sz WHERE sz.case_id = :c""", {"c": case_id}) or {}
    empty = rows(conn, """SELECT sz.memo_no, sz.book_id, sz.start_page FROM seizure sz WHERE sz.case_id = :c
                          AND NOT EXISTS (SELECT 1 FROM seized_item si WHERE si.seizure_id = sz.id) ORDER BY sz.id""", {"c": case_id})
    tally = {r["status"]: r["n"] for r in rows(conn, """SELECT t.status, count(*) AS n FROM tally t JOIN seized_item si ON si.id = t.seized_item_id
                                                        JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id = :c GROUP BY 1""", {"c": case_id})}
    waiting_labels = rows(conn, """SELECT r.book_id, r.code, r.start_page, r.end_page, r.review_reasons[1] AS why FROM v_span_review r JOIN book b ON b.id = r.book_id
                                   WHERE b.case_id = :c AND r.review_state = 'needs_person' ORDER BY r.book_id, r.start_page""", {"c": case_id})
    waiting_issues = rows(conn, """SELECT i.id, i.kind, i.book_id, left(i.description, 240) AS description FROM v_issue_needing_person i
                                   WHERE i.case_id = :c AND i.span_id IS NULL ORDER BY i.id""", {"c": case_id})
    jobs = rows(conn, """SELECT j.id, j.kind, j.book_id, j.status, j.stage, left(coalesce(j.last_error, ''), 200) AS last_error FROM job j
                         WHERE j.case_id = :c AND j.status IN ('queued', 'running', 'failed') ORDER BY j.id""", {"c": case_id})
    blocked = rows(conn, """SELECT e.job_id, e.stage, left(e.message, 240) AS message FROM job_event e JOIN job j ON j.id = e.job_id
                            WHERE j.case_id = :c AND e.level = 'gate_blocked'
                              AND e.id = (SELECT max(e2.id) FROM job_event e2 JOIN job j2 ON j2.id = e2.job_id WHERE j2.book_id = j.book_id AND e2.stage = e.stage)
                            ORDER BY e.id""", {"c": case_id})

    def total(key: str) -> int:
        return sum(b["not_covered"][key]["count"] for b in books)

    reasons = []
    for key, words in (("pages_without_text", "page(s) that are not blank gave no text"), ("pages_without_label", "page(s) have no label"),
                       ("papers_nothing_read", "paper(s) of a part that is read gave no value at all"),
                       ("model_not_done", "paper(s) the language model failed on or did not reach")):
        if total(key):
            reasons.append(f"{total(key)} {words}")
    if empty:
        reasons.append(f"{len(empty)} seizure memo(s) with no article read")
    if idx.get("not_located"):
        reasons.append(f"{idx['not_located']} of {idx['lines']} line(s) of the police index not located among the pages")
    if waiting_labels or waiting_issues:
        reasons.append(f"{len(waiting_labels)} label(s) and {len(waiting_issues)} issue(s) wait for a person")
    if jobs:
        reasons.append(f"{len(jobs)} job(s) failed, queued or still running")
    if blocked:
        reasons.append(f"{len(blocked)} stage(s) did not start because a gate was closed")
    if not books:
        reasons.append("no file has been uploaded")
    return {
        "case_id": case_id, "complete": not reasons, "not_complete_because": reasons,
        "totals": {"files": len(books), "pages": sum(b["pages"]["in_file"] for b in books), "pages_with_text": sum(b["pages"]["with_text"] for b in books),
                   "pages_labelled": sum(b["pages"]["labelled"] for b in books), "labels": sum(b["labels"]["total"] for b in books),
                   "labels_accepted_automatically": sum(b["labels"]["auto"] for b in books), "labels_confirmed": sum(b["labels"]["confirmed"] for b in books),
                   "papers_read": sum(b["papers"]["with_values"] for b in books), "values_taken": sum(b["papers"]["values_taken"] for b in books),
                   "seizure_memos": memos.get("memos", 0), "seized_articles": memos.get("articles", 0)},
        "files": books,
        "police_index": {**idx, "not_located": _cut(not_located)},
        "seizure": {"memos": memos.get("memos", 0), "articles": memos.get("articles", 0), "memos_without_articles": _cut(empty),
                    "tally": {"found": tally.get("MATCHED", 0) + tally.get("PARTIAL", 0), "likely": tally.get("PROBABLE", 0),
                              "not_found": tally.get("NOT_SUPPLIED", 0) + tally.get("REJECTED", 0)}},
        "waiting_for_a_person": {"labels": _cut(waiting_labels), "issues": _cut(waiting_issues)},
        "jobs_not_finished": jobs, "stages_that_did_not_start": blocked,
        "language_model_on": llm.enabled(),
    }
