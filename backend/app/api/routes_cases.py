"""Cases, books (the two upload buttons), pages, jobs and search.

Every fact returned by a read carries its page reference; every write records the user (architecture 19.3).
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import Connection

from app import llm
from app.api.deps import NOT_FOUND, administrator, case_of, db, open_case, reader, reviewer
from app.config import get_settings
from app.core import storage
from app.core.security import User
from app.db.session import one, rows, scalar
from app.pipeline import runner, s12_checks
from app.rag import retrieval
from app.services import books, completeness, processing, purge
from app.services import charge_sheets as charge_sheets_service
from app.services.books import Refused

router = APIRouter(tags=["cases"])


class CaseIn(BaseModel):
    label: str = Field(min_length=2, max_length=120)
    court: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=2000)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


# --------------------------------------------------------------------------- cases
@router.get("/cases")
def list_cases(user: User = Depends(reader), conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    return rows(conn, """
        SELECT c.id, c.label, c.court, c.notes, c.created_at,
               (SELECT count(*) FROM book b WHERE b.case_id = c.id) AS books,
               (SELECT coalesce(sum(b.page_count), 0) FROM book b WHERE b.case_id = c.id) AS pages,
               (SELECT count(*) FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = c.id) AS reports,
               (SELECT count(*) FROM issue i WHERE i.case_id = c.id AND i.status = 'open') AS open_issues,
               c.created_by,
               (SELECT string_agg(DISTINCT f.fir_no, ', ') FROM fir f WHERE f.case_id = c.id AND f.is_this_case) AS fir_numbers,
               (SELECT string_agg(DISTINCT cs.ps_name, ', ') FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = c.id) AS police_stations,
               (SELECT count(*) FROM book b WHERE b.case_id = c.id AND b.state = 'finished') AS files_finished,
               (SELECT count(*) FROM book b WHERE b.case_id = c.id AND b.state IN ('uploaded', 'processing')) AS files_processing,
               (SELECT count(*) FROM book b WHERE b.case_id = c.id AND b.state = 'failed') AS files_failed,
               (SELECT max(j.created_at) FROM job j WHERE j.case_id = c.id) AS last_activity
        FROM court_case c
        WHERE :admin OR EXISTS (SELECT 1 FROM case_member m WHERE m.case_id = c.id AND m.user_id = :u)
        ORDER BY c.label""", {"admin": user.role == "administrator", "u": user.id})


@router.get("/overview")
def overview(user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """The operational summary for the signed-in user: only the cases they may open. Every number is a count of
    real rows; nothing is estimated. Used by the Overview dashboard."""
    scope = {"admin": user.role == "administrator", "u": user.id}
    mine = "(SELECT c.id FROM court_case c WHERE :admin OR EXISTS (SELECT 1 FROM case_member m WHERE m.case_id = c.id AND m.user_id = :u))"
    totals = one(conn, f"""
        SELECT (SELECT count(*) FROM court_case WHERE id IN {mine}) AS cases,
               (SELECT count(*) FROM book WHERE case_id IN {mine}) AS files,
               (SELECT coalesce(sum(page_count), 0) FROM book WHERE case_id IN {mine}) AS pages,
               (SELECT count(*) FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE f.case_id IN {mine}) AS reports,
               (SELECT count(*) FROM issue WHERE case_id IN {mine} AND status = 'open') AS open_issues,
               -- D-31: what waits for a person is what a check found something against; the rest is accepted automatically.
               -- The three names are kept for the screens; their counts now follow that rule.
               (SELECT count(*) FROM v_issue_needing_person WHERE case_id IN {mine}) AS open_high_issues,
               (SELECT count(*) FROM v_span_review r JOIN book b ON b.id = r.book_id WHERE b.case_id IN {mine} AND r.review_state = 'needs_person' AND r.code <> 'X99') AS spans_to_confirm,
               (SELECT count(*) FROM v_span_review r JOIN book b ON b.id = r.book_id WHERE b.case_id IN {mine} AND r.review_state = 'auto') AS spans_accepted_automatically,
               (SELECT count(*) FROM segment_span s JOIN book b ON b.id = s.book_id WHERE b.case_id IN {mine} AND s.code = 'X99') AS pages_unlabelled,
               (SELECT count(*) FROM charge_sheet_extent e JOIN book b ON b.id = e.book_id WHERE b.case_id IN {mine} AND e.confirmed_by IS NULL
                  AND EXISTS (SELECT 1 FROM v_issue_needing_person i WHERE i.book_id = b.id
                              AND i.kind IN ('report_assumed_for_file', 'supplement_without_original', 'fir_number_not_read'))) AS boundaries_to_confirm,
               (SELECT count(*) FROM tally t JOIN seized_item si ON si.id = t.seized_item_id JOIN seizure sz ON sz.id = si.seizure_id
                 WHERE sz.case_id IN {mine} AND t.status = 'PROBABLE') AS probable_matches,
               (SELECT count(*) FROM tally t JOIN seized_item si ON si.id = t.seized_item_id JOIN seizure sz ON sz.id = si.seizure_id
                 WHERE sz.case_id IN {mine} AND t.status IN ('NOT_SUPPLIED', 'REJECTED')) AS items_not_supplied,
               (SELECT count(*) FROM seized_item si JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id IN {mine}) AS seized_items""", scope)
    return {
        "totals": totals,
        "files_by_state": rows(conn, f"SELECT state, count(*) AS n FROM book WHERE case_id IN {mine} GROUP BY state ORDER BY state", scope),
        "jobs_by_status": rows(conn, f"SELECT status, count(*) AS n FROM job WHERE case_id IN {mine} GROUP BY status ORDER BY status", scope),
        "issues_by_kind": rows(conn, f"""SELECT kind, severity, count(*) AS n FROM issue WHERE case_id IN {mine} AND status = 'open'
                                         GROUP BY kind, severity ORDER BY (severity = 'high') DESC, n DESC LIMIT 20""", scope),
        "recent_jobs": rows(conn, f"""
            SELECT j.id, j.kind, j.status, j.stage, j.case_id, c.label AS case_label, j.book_id, b.file_name, j.created_by, j.created_at,
                   j.finished_at, j.last_error
            FROM job j JOIN court_case c ON c.id = j.case_id LEFT JOIN book b ON b.id = j.book_id
            WHERE j.case_id IN {mine} ORDER BY j.id DESC LIMIT 12""", scope),
        "files_waiting_for_review": rows(conn, f"""
            SELECT b.id, b.case_id, c.label AS case_label, b.file_name, b.kind, b.page_count, b.state, b.uploaded_at,
                   (SELECT count(*) FROM v_span_review r WHERE r.book_id = b.id AND r.review_state = 'needs_person') AS spans_unconfirmed,
                   (SELECT count(*) FROM v_issue_needing_person i WHERE i.book_id = b.id) AS open_issues
            FROM book b JOIN court_case c ON c.id = b.case_id
            WHERE b.case_id IN {mine} AND b.state IN ('review', 'failed') ORDER BY b.uploaded_at DESC LIMIT 12""", scope),
        "recent_cases": rows(conn, f"""
            SELECT c.id, c.label, c.court, c.created_at,
                   (SELECT count(*) FROM book b WHERE b.case_id = c.id) AS files,
                   (SELECT max(j.created_at) FROM job j WHERE j.case_id = c.id) AS last_activity
            FROM court_case c WHERE c.id IN {mine} ORDER BY coalesce((SELECT max(j.created_at) FROM job j WHERE j.case_id = c.id), c.created_at) DESC LIMIT 8""", scope),
        "language_model": {"enabled": llm.enabled(), "model": llm.model_name() if llm.enabled() else None,
                           "calls_last_24h": int(scalar(conn, "SELECT count(*) FROM llm_call WHERE at > now() - interval '24 hours'") or 0)},
    }


@router.post("/cases", status_code=201)
def create_case(body: CaseIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    return books.create_case(conn, user, body.label, body.court, body.notes)


@router.get("/cases/{case_id}")
def get_case(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    open_case(conn, user, case_id)
    case = one(conn, "SELECT * FROM court_case WHERE id = :c", {"c": case_id})
    assert case is not None
    case["books"] = rows(conn, """
        SELECT b.id, b.kind, b.file_name, b.sha256, b.page_count, b.size_bytes, b.uploaded_at, b.uploaded_by, b.state, b.received_on,
               b.for_charge_sheet_id, cs.label AS for_report, b.finished_at, b.finished_by
        FROM book b LEFT JOIN charge_sheet cs ON cs.id = b.for_charge_sheet_id WHERE b.case_id = :c ORDER BY b.id""", {"c": case_id})
    case["reports"] = _reports(conn, case_id)
    return case


def _reports(conn: Connection, case_id: int) -> list[dict[str, Any]]:
    reports = rows(conn, """
        SELECT cs.*, f.fir_no, sup.label AS supplements_label,
               (SELECT string_agg(n.value, ', ' ORDER BY n.id) FROM charge_sheet_note n WHERE n.charge_sheet_id = cs.id AND n.kind = 'court_case_no') AS court_case_no FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id
        LEFT JOIN charge_sheet sup ON sup.id = cs.supplements_id WHERE f.case_id = :c ORDER BY cs.report_date NULLS LAST, cs.id""", {"c": case_id})
    extents = rows(conn, """SELECT e.*, b.file_name FROM charge_sheet_extent e JOIN book b ON b.id = e.book_id
                            WHERE b.case_id = :c ORDER BY e.book_id, e.start_page""", {"c": case_id})
    variants = rows(conn, """SELECT v.* FROM charge_sheet_number_variant v JOIN charge_sheet cs ON cs.id = v.charge_sheet_id
                             JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = :c ORDER BY v.id""", {"c": case_id})
    for r in reports:
        r["extents"] = [e for e in extents if e["charge_sheet_id"] == r["id"]]
        r["number_variants"] = [v for v in variants if v["charge_sheet_id"] == r["id"]]
    return reports


@router.get("/cases/{case_id}/reports")
def reports(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    open_case(conn, user, case_id)
    return _reports(conn, case_id)


@router.get("/cases/{case_id}/index")
def case_index(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """The charge sheet's own index (its list of documents), row by row as written, for every file of the case."""
    open_case(conn, user, case_id)
    items = rows(conn, """SELECT i.*, b.file_name, fb.file_name AS found_file_name FROM document_index_item i JOIN book b ON b.id = i.book_id
                          LEFT JOIN book fb ON fb.id = i.found_book_id WHERE b.case_id = :c ORDER BY i.book_id, i.id""", {"c": case_id})
    numbers = sorted({int(i["serial_no"]) for i in items if (i["serial_no"] or "").isdigit()})
    return {"items": items, "rows": len(items),
            "found": len([i for i in items if i["found_result"] == "FOUND"]), "probable": len([i for i in items if i["found_result"] == "PROBABLE"]),
            "not_found": len([i for i in items if i["found_result"] == "NOT_FOUND"]),
            "not_yet_looked_for": len([i for i in items if i["found_result"] is None]),
            "pages_listed": sum(i["pages_stated"] or 0 for i in items),
            "last_page_listed": max((i["printed_page_to"] or i["printed_page"] or 0 for i in items), default=0) or None,
            "serials_absent": [n for n in range(numbers[0], numbers[-1] + 1) if n not in set(numbers)] if numbers else [],
            "index_pages": sorted({(i["book_id"], i["index_file_page"]) for i in items if i["index_file_page"]})}


@router.get("/cases/{case_id}/check-summary")
def check_summary(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """The zero-row checks for one case. Segmentation is complete only when every count is zero."""
    open_case(conn, user, case_id)
    checks = s12_checks.case_summary(conn, case_id)
    return {"checks": checks, "clean": all(c["rows_found"] == 0 for c in checks)}


# --------------------------------------------------------------------------- uploads (two buttons)
@router.get("/cases/{case_id}/completeness")
def case_completeness(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """What was read, labelled and taken from every file of the case, and the exact list of what was NOT. `complete` is
    true only when every list is empty. Ask it after an upload to know, without opening a screen, whether the analysis
    is finished and whether anything was left out."""
    open_case(conn, user, case_id)
    return completeness.case_completeness(conn, case_id)


@router.get("/books/{book_id}/completeness/pages")
def book_page_ledger(book_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    """One row per page of a file: read by which reader, labelled as what, how many extracted values cite it."""
    _book(conn, user, book_id)
    return completeness.page_ledger(conn, book_id)


class ChargeSheetPiece(BaseModel):
    name: str = Field(min_length=1, max_length=60)                 # its number, or a name when the paper has none
    kind: Literal["original", "supplementary", "further"]
    report_date: date | None = None
    fir_no: str | None = Field(default=None, max_length=60)
    start_page: int | None = Field(default=None, ge=1)               # none: from the first page
    end_page: int | None = Field(default=None, ge=1)                 # none: to the last page


class ChargeSheetsIn(BaseModel):
    charge_sheets: list[ChargeSheetPiece] = Field(min_length=1, max_length=40)


@router.post("/cases/{case_id}/books", status_code=201)
def upload_charge_sheet(case_id: int, file: UploadFile = File(...), charge_sheets: str | None = Form(default=None, max_length=20000), user: User = Depends(reviewer),
                        conn: Connection = Depends(db)) -> dict[str, Any]:
    """Upload a charge sheet PDF. Stores the file untouched, creates the page rows, queues the processing. `charge_sheets`
    (JSON, optional): which charge sheets the file holds, from page to page, said by the person who knows the file (D-48)."""
    open_case(conn, user, case_id)
    said = None
    if charge_sheets:
        try:
            said = ChargeSheetsIn.model_validate_json(charge_sheets).model_dump()["charge_sheets"]
        except ValidationError as exc:
            raise Refused("The list of charge sheets could not be read: " + "; ".join(e["msg"] for e in exc.errors()[:3]), status=422) from exc
    stored = storage.receive_pdf(file.file)
    return books.create_book(conn, user, case_id=case_id, kind="chargesheet", stored=stored, file_name=file.filename or "", charge_sheets=said)


@router.put("/books/{book_id}/charge-sheets")
def say_charge_sheets(book_id: int, body: ChargeSheetsIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    """A person says which charge sheets a file holds, from page to page (D-48). What was already read from the file moves
    to the charge sheet its page belongs to. Nothing is read again."""
    case_id = case_of(conn, user, "book", book_id)
    return charge_sheets_service.declare(conn, user, case_id, book_id, body.model_dump()["charge_sheets"])


@router.get("/books/{book_id}/charge-sheets")
def charge_sheets_of(book_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """The charge sheets a file is under now, from page to page."""
    case_of(conn, user, "book", book_id)
    found = rows(conn, """SELECT cs.label AS name, cs.report_type AS kind, cs.report_date, f.fir_no, e.start_page, e.end_page, e.confirmed_by
                          FROM charge_sheet_extent e JOIN charge_sheet cs ON cs.id = e.charge_sheet_id JOIN fir f ON f.id = cs.fir_id WHERE e.book_id = :b ORDER BY e.start_page""", {"b": book_id})
    return {"book_id": book_id, "page_count": scalar(conn, "SELECT page_count FROM book WHERE id = :b", {"b": book_id}), "charge_sheets": found}


@router.post("/cases/{case_id}/books/supplementary", status_code=201)
def upload_supplementary(case_id: int, file: UploadFile = File(...), for_charge_sheet_id: int = Form(...),
                         received_on: date = Form(...), user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Upload supplementary documents. The report it is for and the date received are REQUIRED. Always a new book."""
    open_case(conn, user, case_id)
    stored = storage.receive_pdf(file.file)
    return books.create_book(conn, user, case_id=case_id, kind="supplementary", stored=stored, file_name=file.filename or "",
                             received_on=received_on, for_charge_sheet_id=for_charge_sheet_id)


# --------------------------------------------------------------------------- one book
def _book(conn: Connection, user: User, book_id: int) -> dict[str, Any]:
    case_of(conn, user, "book", book_id)
    book = one(conn, "SELECT * FROM book WHERE id = :b", {"b": book_id})
    assert book is not None
    return book


@router.get("/books/{book_id}")
def get_book(book_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    book = _book(conn, user, book_id)
    book["coverage"] = s12_checks.book_coverage(conn, book_id)
    book["offset_runs"] = rows(conn, "SELECT * FROM v_page_offset_runs WHERE book_id = :b ORDER BY from_file_page", {"b": book_id})
    book["index"] = rows(conn, "SELECT * FROM document_index_item WHERE book_id = :b ORDER BY id", {"b": book_id})
    book["jobs"] = rows(conn, "SELECT id, kind, status, stage, attempts, last_error, created_at, finished_at, payload FROM job WHERE book_id = :b ORDER BY id DESC", {"b": book_id})
    return book


@router.get("/books/{book_id}/pages")
def book_pages(book_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    _book(conn, user, book_id)
    return rows(conn, """
        SELECT p.id, p.file_page, p.printed_page, p.page_offset, p.typed_part_no, p.part_page, p.printed_page_confidence,
               p.printed_page_source, p.is_blank, p.has_text_layer, p.typed_text, p.width_px, p.height_px, (p.image_path IS NOT NULL) AS has_image,
               (SELECT count(*) FROM page_ocr o WHERE o.page_id = p.id) AS readings,
               (SELECT count(*) FROM ocr_disagreement d WHERE d.page_id = p.id AND d.chosen_reading IS NULL) AS open_disagreements,
               (SELECT count(*) FROM issue i WHERE i.page_id = p.id AND i.status = 'open') AS open_issues,
               (SELECT json_agg(json_build_object('span_id', s.id, 'code', s.code, 'region', s.region, 'confirmed', s.confirmed_by IS NOT NULL,
                                                  'charge_sheet_id', s.charge_sheet_id, 'review_state', r.review_state,
                                                  'review_reasons', r.review_reasons) ORDER BY s.id)
                  FROM segment_span s JOIN v_span_review r ON r.span_id = s.id
                  WHERE s.book_id = p.book_id AND p.file_page BETWEEN s.start_page AND s.end_page) AS spans,
               (SELECT json_agg(json_build_object('original_book_id', op.book_id, 'original_file_page', op.file_page, 'kind', d.kind, 'similarity', d.similarity))
                  FROM page_duplicate d JOIN page op ON op.id = d.original_page_id WHERE d.page_id = p.id) AS duplicate_of
        FROM page p WHERE p.book_id = :b ORDER BY p.file_page""", {"b": book_id})


@router.get("/books/{book_id}/coverage")
def book_coverage(book_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """The reconciliation row: pages in book, covered, confirmed, in X99; and the gate result with its reasons."""
    _book(conn, user, book_id)
    return {**s12_checks.book_coverage(conn, book_id), "pages": s12_checks.uncovered_pages(conn, book_id)}


@router.post("/books/{book_id}/continue")
def continue_book(book_id: int, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    """After review: queue extraction, the seizure list, the supplied items and the tally for this book."""
    return {"job_id": books.continue_book(conn, user, _book(conn, user, book_id))}


@router.post("/books/{book_id}/finish")
def finish_book(book_id: int, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Mark the book finished. Refused by the DATABASE while any coverage check shows rows."""
    return books.finish_book(conn, user, _book(conn, user, book_id))


@router.post("/books/{book_id}/reopen")
def reopen_book(book_id: int, body: ReasonIn, user: User = Depends(administrator), conn: Connection = Depends(db)) -> dict[str, str]:
    books.reopen_book(conn, user, _book(conn, user, book_id), body.reason)
    return {"status": "reopened"}


class ConfirmIn(BaseModel):
    confirm: str = Field(min_length=1, max_length=300)


@router.post("/books/{book_id}/delete")
def delete_book(book_id: int, body: ConfirmIn, user: User = Depends(administrator), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Delete one uploaded PDF and EVERYTHING that came from it. Administrators only; type the file name to confirm.
    All or nothing. The audit log keeps a record of what was deleted."""
    return purge.delete_book(conn, user, _book(conn, user, book_id), body.confirm)


@router.post("/cases/{case_id}/delete")
def delete_case(case_id: int, body: ConfirmIn, user: User = Depends(administrator), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Delete a whole case: every file and everything read from them. Administrators only; type the case label to confirm."""
    open_case(conn, user, case_id)
    case = one(conn, "SELECT * FROM court_case WHERE id = :c", {"c": case_id})
    assert case is not None
    return purge.delete_case(conn, user, case, body.confirm)


@router.get("/books/{book_id}/verify-file")
def verify_file(book_id: int, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Re-hash the stored original and compare with the SHA-256 recorded at upload."""
    book = _book(conn, user, book_id)
    path = storage.original_path(book["case_id"], book["sha256"])
    return {"book_id": book_id, "sha256": book["sha256"], "file_present": path.exists(),
            "unchanged": path.exists() and storage.verify_original(path, book["sha256"])}


@router.get("/books/{book_id}/file")
def download_original(book_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> FileResponse:
    book = _book(conn, user, book_id)
    path = storage.original_path(book["case_id"], book["sha256"])
    if not path.exists():
        raise NOT_FOUND
    return FileResponse(path, media_type="application/pdf", filename=f"book-{book_id}.pdf",
                        headers={"Content-Disposition": f'attachment; filename="book-{book_id}.pdf"'})


# --------------------------------------------------------------------------- pages
@router.get("/pages/{page_id}/image")
def page_image(page_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> FileResponse:
    case_of(conn, user, "page", page_id)
    page = one(conn, "SELECT image_path FROM page WHERE id = :p", {"p": page_id})
    if page is None or not page["image_path"]:
        raise NOT_FOUND
    try:
        path = storage.resolve_under(get_settings().page_images_dir, page["image_path"])
    except ValueError as exc:
        raise NOT_FOUND from exc
    if not path.exists():
        raise NOT_FOUND
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, no-store"})


@router.get("/pages/{page_id}/ocr")
def page_ocr(page_id: int, words: bool = False, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """The readings of one page side by side, and where they disagree."""
    case_of(conn, user, "page", page_id)
    page = one(conn, "SELECT id, book_id, file_page, printed_page, page_offset, typed_part_no, part_page FROM page WHERE id = :p", {"p": page_id})
    cols = "engine, text, avg_confidence, engine_version, lang, word_count, low_conf_words" + (", words_json" if words else "")
    return {"page": page,
            "readings": rows(conn, f"SELECT {cols} FROM page_ocr WHERE page_id = :p ORDER BY engine", {"p": page_id}),
            "disagreements": rows(conn, """SELECT d.*, i.status AS issue_status FROM ocr_disagreement d LEFT JOIN issue i ON i.id = d.issue_id
                                           WHERE d.page_id = :p ORDER BY d.is_digit DESC, d.id""", {"p": page_id})}


# --------------------------------------------------------------------------- jobs
@router.get("/processing")
def processing_overview(user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Every running and queued job of the user's cases with its stage and percentage, then the most recent others."""
    return processing.overview(conn, user_id=user.id, is_admin=user.role == "administrator")


@router.get("/cases/{case_id}/jobs")
def case_jobs(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    open_case(conn, user, case_id)
    return rows(conn, """SELECT j.id, j.kind, j.book_id, b.file_name, j.status, j.stage, j.attempts, j.last_error, j.created_by, j.created_at,
                                j.finished_at, j.payload, j.progress FROM job j LEFT JOIN book b ON b.id = j.book_id
                         WHERE j.case_id = :c ORDER BY j.id DESC LIMIT 200""", {"c": case_id})


@router.get("/jobs/{job_id}")
def job(job_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    case_of(conn, user, "job", job_id)
    view = runner.job_view(conn, job_id)
    assert view is not None
    return view


# --------------------------------------------------------------------------- search
@router.get("/cases/{case_id}/search")
def search(case_id: int, q: str = Query(min_length=2, max_length=500), mode: str = Query("hybrid", pattern="^(hybrid|exact|semantic)$"),
           book_id: int | None = None, charge_sheet_id: int | None = None, segment_code: str | None = Query(default=None, max_length=8),
           user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Exact, semantic or hybrid search inside ONE case. Every hit has its file page and shows why it was returned."""
    open_case(conn, user, case_id)
    return retrieval.search(conn, case_id, q, mode, {"book_id": book_id, "charge_sheet_id": charge_sheet_id, "segment_code": segment_code})


@router.get("/cases/{case_id}/search/context")
def search_context(case_id: int, chunk_id: list[str] = Query(..., max_length=20), user: User = Depends(reader),
                   conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    open_case(conn, user, case_id)
    if any(len(c) > 40 for c in chunk_id):
        raise Refused("Bad chunk id.", status=422)
    return retrieval.expand(conn, case_id, chunk_id)


@router.get("/segment-codes")
def segment_codes(_: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    return {"codes": rows(conn, "SELECT * FROM segment_code ORDER BY family, code"),
            "statuses": rows(conn, "SELECT * FROM status_value ORDER BY status")}
