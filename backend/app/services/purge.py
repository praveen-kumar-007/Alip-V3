"""Deleting a PDF (book) or a whole case, completely (user's request of 30 November 2026).

"When we delete any PDF the relevant data should also be deleted, so that there are no conflicts."

Deleting a book removes, in ONE transaction, the book and everything that came from it:
  its pages and page images, every OCR reading and disagreement, its issues, duplicate links (in both directions),
  index rows, spans, report boundaries, every extracted value read from its pages, the seizure memos and seized
  items read from it, the supplied items found in it, their identifiers, every tally line or reference that
  rested on them, its search index, its jobs, and the stored PDF itself.
A report that then has no page left anywhere is removed with its statuses; an FIR with no report left is removed.
Afterwards the tally of the case is queued again, so every remaining item shows where it is found NOW.

What is never deleted: the audit log. The deletion itself is written there with the file name, the SHA-256 and
the count of every kind of row removed, so that what existed can always be told.

Rules:
  * administrators only (checked in the route), with the name typed as confirmation;
  * all or nothing: if any row cannot be removed the whole deletion is rolled back and nothing changes;
  * a charge-sheet book cannot be deleted while a supplementary upload is filed "for" one of the reports that
    live only in it: delete that supplementary upload first (or delete the whole case). This keeps a later
    upload from being left pointing at a report that no longer exists;
  * a book being processed cannot be deleted: wait for its job to end.
"""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text

from app.config import get_settings
from app.core import storage
from app.core.audit import audit
from app.core.security import User
from app.db.session import execute, one, rows, scalar
from app.pipeline import runner, s9c_people, s9d_entities
from app.pipeline.s8_extract import EXTRACTION_TABLES
from app.services.books import Refused

ITEM_TABLES = ["item_physical", "item_cheque", "item_contract_note", "item_register", "item_minute_book", "item_document"]


def _n(conn: Connection, sql: str, params: dict[str, Any]) -> int:
    return execute(conn, sql, params)


def _purge_book_rows(conn: Connection, book: dict[str, Any]) -> dict[str, int]:
    """Remove every row that belongs to one book. The caller has set alip.purge and checked the rules."""
    b = {"b": book["id"]}
    gone: dict[str, int] = {}
    pages = "(SELECT id FROM page WHERE book_id = :b)"
    spans = "(SELECT id FROM segment_span WHERE book_id = :b)"
    seized = "(SELECT id FROM seized_item WHERE book_id = :b)"
    supplied = "(SELECT id FROM handover_item WHERE book_id = :b)"

    # ---- search index, model-call records, jobs
    gone["search leaves"] = _n(conn, "DELETE FROM chunk WHERE book_id = :b", b)          # chunk_term follows (ON DELETE CASCADE)
    _n(conn, "DELETE FROM chunk_version WHERE book_id = :b", b)
    gone["model call records"] = _n(conn, "DELETE FROM llm_call WHERE book_id = :b", b)
    _n(conn, "DELETE FROM job_event WHERE job_id IN (SELECT id FROM job WHERE book_id = :b)", b)
    gone["jobs"] = _n(conn, "DELETE FROM job WHERE book_id = :b", b)

    # ---- a person's recorded decisions on this book's boundaries and on the tally lines of its seized items
    _n(conn, "DELETE FROM review WHERE entity = 'charge_sheet_extent' AND entity_id IN (SELECT id::text FROM charge_sheet_extent WHERE book_id = :b)", b)
    _n(conn, f"DELETE FROM review WHERE entity = 'tally' AND entity_id IN (SELECT id::text FROM tally WHERE seized_item_id IN {seized})", b)

    # ---- tally: lines and references that rested on this book's seized or supplied items
    _n(conn, f"DELETE FROM tally_reference WHERE handover_item_id IN {supplied} OR tally_id IN (SELECT id FROM tally WHERE seized_item_id IN {seized})", b)
    gone["tally lines"] = _n(conn, f"DELETE FROM tally WHERE seized_item_id IN {seized}", b)
    _n(conn, f"DELETE FROM tally WHERE status = 'UNLISTED' AND handover_item_id IN {supplied}", b)
    # the history of lines that no longer exist goes too (the deletion itself is in the audit log)
    _n(conn, f"DELETE FROM tally_history WHERE seized_item_id IN {seized} OR (seized_item_id IS NULL AND handover_item_id IN {supplied})", b)
    # a seized item of ANOTHER book whose match was a paper in this book is "not found yet" again; the tally re-run
    # that follows looks in the papers that remain
    gone["tally lines reset"] = _n(conn, f"""
        UPDATE tally SET status = 'NOT_SUPPLIED', handover_item_id = NULL, pass_no = NULL, similarity = NULL, missing_pages = NULL,
                         matched_on = NULL, supplied_text = NULL, confirmed_by = NULL
        WHERE handover_item_id IN {supplied}""", b)
    # the checks by rules R1-R9 (D-44) of this book's articles, and every check that cites a page of this book as a
    # document, a mention or a near miss: the citation would point at a file that no longer exists
    gone["rule checks"] = _n(conn, f"""
        DELETE FROM seizure_check WHERE seized_item_id IN {seized}
           OR documents @> jsonb_build_array(jsonb_build_object('book_id', CAST(:b AS int)))
           OR mentions @> jsonb_build_array(jsonb_build_object('book_id', CAST(:b AS int)))
           OR near_misses @> jsonb_build_array(jsonb_build_object('book_id', CAST(:b AS int)))""", b)

    # ---- identifiers and type-specific fields of the items
    gone["identifiers"] = _n(conn, f"DELETE FROM doc_identifier WHERE seized_item_id IN {seized} OR handover_item_id IN {supplied}", b)
    for t in ITEM_TABLES:
        _n(conn, f"DELETE FROM {t} WHERE seized_item_id IN {seized} OR handover_item_id IN {supplied}", b)

    # ---- reviews, OCR disagreements, issues
    _n(conn, f"DELETE FROM review WHERE span_id IN {spans} OR issue_id IN (SELECT id FROM issue WHERE book_id = :b OR page_id IN {pages} OR span_id IN {spans})", b)
    gone["reading disagreements"] = _n(conn, f"DELETE FROM ocr_disagreement WHERE page_id IN {pages}", b)
    gone["issues"] = _n(conn, f"DELETE FROM issue WHERE book_id = :b OR page_id IN {pages} OR span_id IN {spans}", b)

    # ---- extracted values (the 23 parts). Links between rows are cut first, then children before parents.
    for t in EXTRACTION_TABLES:
        _n(conn, f"UPDATE {t} SET superseded_by = NULL WHERE superseded_by IN (SELECT id FROM {t} WHERE book_id = :b)", b)
    _n(conn, "UPDATE custody_event SET order_event_id = NULL WHERE order_event_id IN (SELECT id FROM custody_event WHERE book_id = :b)", b)
    _n(conn, f"UPDATE custody_movement SET seized_item_id = NULL WHERE seized_item_id IN {seized}", b)
    seizures = "(SELECT id FROM seizure WHERE book_id = :b)"
    _n(conn, f"UPDATE panchnama SET seizure_id = NULL WHERE seizure_id IN {seizures}", b)
    _n(conn, f"DELETE FROM panch WHERE seizure_id IN {seizures} AND panchnama_id IS NULL", b)
    _n(conn, f"UPDATE panch SET seizure_id = NULL WHERE seizure_id IN {seizures}", b)
    for parent, child, col in (("statement", "statement_mention", "statement_id"), ("expert_report", "expert_report_item", "expert_report_id"),
                               ("panchnama", "panch", "panchnama_id"), ("identification_parade", "identification_parade_witness", "parade_id")):
        _n(conn, f"DELETE FROM {child} WHERE {col} IN (SELECT id FROM {parent} WHERE book_id = :b)", b)
    extracted = 0
    for t in reversed(EXTRACTION_TABLES):
        extracted += _n(conn, f"DELETE FROM {t} WHERE book_id = :b", b)
    gone["extracted values"] = extracted
    _n(conn, "DELETE FROM fact_source WHERE book_id = :b", b)
    _n(conn, "UPDATE fir SET span_id = NULL, book_id = NULL, page_ref = NULL WHERE book_id = :b", b)

    # ---- seizure list and supplied papers
    _n(conn, f"UPDATE seized_item SET parent_item_id = NULL WHERE parent_item_id IN {seized}", b)
    _n(conn, f"UPDATE handover_item SET parent_item_id = NULL WHERE parent_item_id IN {supplied}", b)
    gone["seized items"] = _n(conn, "DELETE FROM seized_item WHERE book_id = :b", b)
    _n(conn, f"DELETE FROM charge_sheet_seizure WHERE seizure_id IN {seizures}", b)
    gone["seizure memos"] = _n(conn, "DELETE FROM seizure WHERE book_id = :b AND NOT EXISTS (SELECT 1 FROM seized_item si WHERE si.seizure_id = seizure.id)", b)
    gone["supplied items"] = _n(conn, "DELETE FROM handover_item WHERE book_id = :b", b)
    _n(conn, "DELETE FROM handover_event WHERE book_id = :b AND NOT EXISTS (SELECT 1 FROM handover_item hi WHERE hi.event_id = handover_event.id)", b)

    # ---- index, report numbers and boundaries, spans
    gone["index rows"] = _n(conn, "DELETE FROM document_index_item WHERE book_id = :b", b)
    # a line of ANOTHER file's index that was found in this file is found nowhere once this file is gone (seen on
    # 5 December 2026: the delete of a case stopped on the index of file 1 pointing at pages of file 2)
    _n(conn, """UPDATE document_index_item SET found_result = 'NOT_FOUND', found_book_id = NULL, found_page = NULL, found_page_end = NULL,
                       found_how = 'not found in the files uploaded so far (the file it was found in was deleted)' WHERE found_book_id = :b""", b)
    _n(conn, f"DELETE FROM charge_sheet_number_variant WHERE book_id = :b OR page_id IN {pages}", b)
    _n(conn, "DELETE FROM charge_sheet_change WHERE book_id = :b", b)
    reports = [r["charge_sheet_id"] for r in rows(conn, "SELECT DISTINCT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b", b)]
    reports += [r["charge_sheet_id"] for r in rows(conn, "SELECT DISTINCT charge_sheet_id FROM segment_span WHERE book_id = :b AND charge_sheet_id IS NOT NULL", b)]
    gone["report boundaries"] = _n(conn, "DELETE FROM charge_sheet_extent WHERE book_id = :b", b)
    _n(conn, f"UPDATE segment_span SET parent_span_id = NULL WHERE parent_span_id IN {spans}", b)
    gone["spans"] = _n(conn, "DELETE FROM segment_span WHERE book_id = :b", b)

    # ---- pages, readings, the book
    _n(conn, f"DELETE FROM page_duplicate WHERE page_id IN {pages} OR original_page_id IN {pages}", b)
    gone["readings"] = _n(conn, f"DELETE FROM page_ocr WHERE page_id IN {pages}", b)
    gone["pages"] = _n(conn, "DELETE FROM page WHERE book_id = :b", b)
    # Whatever else still names the file, found from the database's own list of links, so that a table added later
    # cannot stop a delete (5 December 2026: a case delete stopped twice, on the index lines found in another file and
    # on the law sections not found). A link that may be empty is emptied; a row that cannot exist without the file goes.
    for ref in rows(conn, """SELECT c.conrelid::regclass::text AS tbl, a.attname AS col, a.attnotnull AS required FROM pg_constraint c
                             JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
                             WHERE c.contype = 'f' AND c.confrelid = 'alip.book'::regclass AND c.conrelid <> 'alip.book'::regclass"""):
        table = ref["tbl"].split(".")[-1]
        if ref["required"]:
            _n(conn, f'DELETE FROM {table} WHERE "{ref["col"]}" = :b', b)
        else:
            _n(conn, f'UPDATE {table} SET "{ref["col"]}" = NULL WHERE "{ref["col"]}" = :b', b)
    _n(conn, "DELETE FROM book WHERE id = :b", b)

    # ---- reports and FIRs that have nothing left
    gone["reports"] = sum(_drop_report_if_empty(conn, cs) for cs in sorted(set(reports), reverse=True))
    return {k: v for k, v in gone.items() if v}


def _drop_report_if_empty(conn: Connection, cs_id: int) -> int:
    """Remove a report that no longer has a page anywhere and that nothing else points at."""
    p = {"cs": cs_id}
    still_used = scalar(conn, """
        SELECT (SELECT count(*) FROM charge_sheet_extent WHERE charge_sheet_id = :cs) + (SELECT count(*) FROM segment_span WHERE charge_sheet_id = :cs)
             + (SELECT count(*) FROM book WHERE for_charge_sheet_id = :cs) + (SELECT count(*) FROM charge_sheet WHERE supplements_id = :cs)
             + (SELECT count(*) FROM segment_status WHERE other_charge_sheet_id = :cs)""", p)
    if still_used:
        return 0
    fir = one(conn, "SELECT fir_id FROM charge_sheet WHERE id = :cs", p)
    if fir is None:
        return 0
    for t in EXTRACTION_TABLES:                                   # values a person entered against the report with no page left
        execute(conn, f"UPDATE {t} SET charge_sheet_id = NULL WHERE charge_sheet_id = :cs", p)
    for sql in ("DELETE FROM segment_status WHERE charge_sheet_id = :cs", "DELETE FROM charge_sheet_number_variant WHERE charge_sheet_id = :cs",
                "DELETE FROM charge_sheet_change WHERE charge_sheet_id = :cs", "DELETE FROM charge_sheet_seizure WHERE charge_sheet_id = :cs",
                "DELETE FROM fact_source WHERE entity = 'charge_sheet' AND entity_id = :cs",
                "UPDATE issue SET charge_sheet_id = NULL WHERE charge_sheet_id = :cs", "UPDATE chunk SET charge_sheet_id = NULL WHERE charge_sheet_id = :cs",
                "DELETE FROM charge_sheet WHERE id = :cs"):
        execute(conn, sql, p)
    f = {"f": fir["fir_id"]}
    if not scalar(conn, "SELECT count(*) FROM charge_sheet WHERE fir_id = :f", f):
        execute(conn, "DELETE FROM fir_section WHERE fir_id = :f", f)
        execute(conn, "DELETE FROM fact_source WHERE entity = 'fir' AND entity_id = :f", f)
        execute(conn, "DELETE FROM fir WHERE id = :f", f)
    return 1


def _remove_files(book: dict[str, Any]) -> None:
    """The stored PDF (made read-only at upload), its page images and raw OCR output."""
    s = get_settings()
    try:
        pdf = storage.original_path(book["case_id"], book["sha256"])
        if pdf.exists():
            os.chmod(pdf, stat.S_IWRITE | stat.S_IREAD)
            pdf.unlink()
    except (OSError, ValueError):
        pass
    # a copy of the same PDF kept aside by an operator (data/kept_originals_<date>/, see RUNBOOK) goes too, so the file
    # is gone from the server, not only from the case (user, 6 Dec 2026: "its full data should be deleted")
    for kept in s.data_dir.glob(f"kept_originals_*/*{book['sha256']}*"):
        try:
            os.chmod(kept, stat.S_IWRITE | stat.S_IREAD)
            kept.unlink()
        except OSError:
            pass
    for folder in (s.page_images_dir / str(book["id"]), s.ocr_dir / str(book["id"])):
        shutil.rmtree(Path(folder), ignore_errors=True)


def delete_book(conn: Connection, user: User, book: dict[str, Any], confirm: str) -> dict[str, Any]:
    if confirm.strip() != book["file_name"]:
        raise Refused("To delete this file, type its name exactly as shown.", status=422)
    if one(conn, "SELECT 1 AS x FROM job WHERE book_id = :b AND status IN ('queued','running')", {"b": book["id"]}):
        raise Refused("This file is being processed. Wait for the job to end, then delete it.")
    blocking = rows(conn, """
        SELECT s.id, s.file_name, cs.label FROM book s JOIN charge_sheet cs ON cs.id = s.for_charge_sheet_id
        WHERE s.id <> :b AND s.for_charge_sheet_id IN (SELECT charge_sheet_id FROM charge_sheet_extent WHERE book_id = :b)
          AND NOT EXISTS (SELECT 1 FROM charge_sheet_extent e WHERE e.charge_sheet_id = s.for_charge_sheet_id AND e.book_id <> :b)""",
                    {"b": book["id"]})
    if blocking:
        names = "; ".join(f"“{r['file_name']}” (for {r['label']})" for r in blocking)
        raise Refused(f"Supplementary uploads are filed for a report that exists only in this file: {names}. "
                      "Delete those supplementary uploads first, or delete the whole case.")
    conn.execute(text("SELECT set_config('alip.purge', 'on', true)"))
    removed = _purge_book_rows(conn, book)
    # the people of the case, grouped again from the names that are left (a person read only from this file goes)
    removed["people"] = s9c_people.run(conn, book["case_id"]).stats.get("old_people_removed", 0)
    s9d_entities.run(conn, book["case_id"])                     # and the places, banks and offices (D-37)
    conn.execute(text("SELECT set_config('alip.purge', 'off', true)"))
    audit(conn, actor=user.username, actor_role=user.role, action="book.delete", entity="book", entity_id=book["id"], case_id=book["case_id"],
          before={"file_name": book["file_name"], "sha256": book["sha256"], "kind": book["kind"], "page_count": book["page_count"],
                  "uploaded_by": book["uploaded_by"], "uploaded_at": book["uploaded_at"], "state": book["state"]},
          after={"deleted": True, "rows_removed": removed})
    c = {"c": book["case_id"]}
    if scalar(conn, "SELECT count(*) FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id = :c", c):
        # every remaining seized item is matched again against the papers that are left
        runner.enqueue(conn, kind="retally", case_id=book["case_id"], created_by=user.username)
    elif not scalar(conn, "SELECT count(*) FROM book WHERE case_id = :c", c):
        # the case has no file left: its old re-tally job records go too, so the case is as empty as a new one
        execute(conn, "DELETE FROM job_event WHERE job_id IN (SELECT id FROM job WHERE case_id = :c AND status NOT IN ('queued','running'))", c)
        execute(conn, "DELETE FROM job WHERE case_id = :c AND status NOT IN ('queued','running')", c)
        execute(conn, "DELETE FROM review WHERE entity = 'tally' AND NOT EXISTS (SELECT 1 FROM tally t WHERE t.id::text = review.entity_id)")
    _remove_files(book)
    return {"deleted": book["file_name"], "rows_removed": removed}


def delete_case(conn: Connection, user: User, case: dict[str, Any], confirm: str) -> dict[str, Any]:
    if confirm.strip() != case["label"]:
        raise Refused("To delete this case, type its label exactly as shown.", status=422)
    c = {"c": case["id"]}
    if one(conn, "SELECT 1 AS x FROM job WHERE case_id = :c AND status = 'running'", c):
        raise Refused("A file of this case is being processed. Wait for the job to end, then delete the case.")
    books = rows(conn, "SELECT * FROM book WHERE case_id = :c ORDER BY (kind = 'supplementary') DESC, id DESC", c)
    conn.execute(text("SELECT set_config('alip.purge', 'on', true)"))
    execute(conn, "UPDATE book SET for_charge_sheet_id = NULL WHERE case_id = :c AND kind = 'chargesheet'", c)
    total: dict[str, int] = {}
    for book in books:                                            # supplementary uploads first, then the charge sheets
        execute(conn, "DELETE FROM job_event WHERE job_id IN (SELECT id FROM job WHERE book_id = :b)", {"b": book["id"]})
        for k, v in _purge_book_rows(conn, book).items():
            total[k] = total.get(k, 0) + v
    # ---- whatever belongs to the case and not to one book
    reports = "(SELECT cs.id FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = :c)"
    persons = "(SELECT id FROM person WHERE case_id = :c)"
    for sql in (
        "DELETE FROM seizure_check_run WHERE case_id = :c",              # its checks go with it (ON DELETE CASCADE)
        "DELETE FROM job_event WHERE job_id IN (SELECT id FROM job WHERE case_id = :c)", "DELETE FROM job WHERE case_id = :c",
        "DELETE FROM llm_call WHERE case_id = :c", "DELETE FROM answer_trace WHERE case_id = :c",
        "DELETE FROM review WHERE issue_id IN (SELECT id FROM issue WHERE case_id = :c)", "DELETE FROM issue WHERE case_id = :c",
        "DELETE FROM review WHERE entity = 'tally' AND NOT EXISTS (SELECT 1 FROM tally t WHERE t.id::text = review.entity_id)",
        "DELETE FROM conflict_decision WHERE case_id = :c",
        *[f"DELETE FROM {t} WHERE case_id = :c" for t in reversed(EXTRACTION_TABLES)],
        "DELETE FROM fact_source WHERE case_id = :c",
        "DELETE FROM tally_reference WHERE tally_id IN (SELECT t.id FROM tally t JOIN seized_item si ON si.id = t.seized_item_id JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id = :c)",
        "DELETE FROM tally WHERE seized_item_id IN (SELECT si.id FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id = :c)",
        "DELETE FROM tally WHERE handover_item_id IN (SELECT hi.id FROM handover_item hi JOIN handover_event e ON e.id = hi.event_id WHERE e.case_id = :c)",
        "DELETE FROM doc_identifier WHERE seized_item_id IN (SELECT si.id FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id = :c)",
        "DELETE FROM seized_item WHERE seizure_id IN (SELECT id FROM seizure WHERE case_id = :c)",
        f"DELETE FROM charge_sheet_seizure WHERE charge_sheet_id IN {reports}", "DELETE FROM seizure WHERE case_id = :c",
        "DELETE FROM handover_item WHERE event_id IN (SELECT id FROM handover_event WHERE case_id = :c)", "DELETE FROM handover_event WHERE case_id = :c",
        f"DELETE FROM segment_status WHERE charge_sheet_id IN {reports}", f"DELETE FROM charge_sheet_number_variant WHERE charge_sheet_id IN {reports}",
        f"DELETE FROM charge_sheet_change WHERE charge_sheet_id IN {reports}",
        f"UPDATE charge_sheet SET supplements_id = NULL, report_type = 'other' WHERE id IN {reports}",
        f"DELETE FROM charge_sheet WHERE id IN {reports}", "DELETE FROM fir WHERE case_id = :c",
        f"DELETE FROM person_merge_suggestion WHERE person_a IN {persons} OR person_b IN {persons}",
        f"DELETE FROM person_name_variant WHERE person_id IN {persons}", "DELETE FROM person WHERE case_id = :c",
        "DELETE FROM person_name_decision WHERE case_id = :c", "DELETE FROM person_name_choice WHERE case_id = :c",
        "UPDATE statute_not_found SET case_id = NULL, book_id = NULL WHERE case_id = :c",
        "DELETE FROM case_member WHERE case_id = :c", "DELETE FROM court_case WHERE id = :c",
    ):
        execute(conn, sql, c)
    conn.execute(text("SELECT set_config('alip.purge', 'off', true)"))
    audit(conn, actor=user.username, actor_role=user.role, action="case.delete", entity="court_case", entity_id=case["id"], case_id=case["id"],
          before={"label": case["label"], "court": case["court"],
                  "files": [{"file_name": b["file_name"], "sha256": b["sha256"], "kind": b["kind"], "page_count": b["page_count"]} for b in books]},
          after={"deleted": True, "rows_removed": total})
    for book in books:
        _remove_files(book)
    shutil.rmtree(get_settings().originals_dir / str(case["id"]), ignore_errors=True)
    return {"deleted": case["label"], "files_deleted": len(books), "rows_removed": total}
