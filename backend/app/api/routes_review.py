"""Review routes: report boundaries, spans, the status board, issues, OCR readings, extracted values."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from app.api.deps import case_of, db, open_case, reader, reviewer
from app.core.security import User
from app.db.session import rows
from app.pipeline.s8_extract import EXTRACTION_TABLES
from app.services import canonical, evidence, review

router = APIRouter(tags=["review"])

PART_OF_TABLE = {
    "complainant": "5 Complainant / informant", "fir_section": "6 FIR sections", "charge_sheet_offence": "7 Offences and sections",
    "charge_sheet_accused": "8-9 Accused (sent up / not sent up)", "charge_sheet_property": "10 Property",
    "charge_sheet_witness": "11 Witness list", "fact_event": "12 Brief facts", "statement": "13 Statements",
    "statement_mention": "13 Persons named in statements", "expert_report": "14 Expert reports", "expert_report_item": "14 Items examined",
    "electronic_certificate": "15 Electronic-record certificates", "panchnama": "16 Panchnamas", "panch": "16 Panch witnesses",
    "custody_event": "17 Arrest, custody, remand, bail", "custody_movement": "16 Seizure receipts / custody of articles",
    "identification_parade": "18 Identification parade", "identification_parade_witness": "18 Parade witnesses",
    "medical_examination": "19 Medical examination", "case_diary_entry": "20 Case diary", "annexure_document": "21 Documentary annexures",
    "sanction": "22 Sanction",
}


class SpanIn(BaseModel):
    code: str = Field(min_length=3, max_length=5)
    start_page: int = Field(ge=1)
    end_page: int = Field(ge=1)
    region: str = "full"
    charge_sheet_id: int | None = None
    parent_span_id: int | None = None
    note: str | None = Field(default=None, max_length=500)
    confirm: bool = True


class SpanPatch(BaseModel):
    code: str | None = Field(default=None, min_length=3, max_length=5)
    start_page: int | None = Field(default=None, ge=1)
    end_page: int | None = Field(default=None, ge=1)
    region: str | None = None
    charge_sheet_id: int | None = None
    parent_span_id: int | None = None
    note: str | None = Field(default=None, max_length=500)


class ReasonIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class BoundaryIn(BaseModel):
    start_page: int | None = Field(default=None, ge=1)
    end_page: int | None = Field(default=None, ge=1)


class ReportIn(BaseModel):
    book_id: int
    start_page: int = Field(ge=1)
    end_page: int = Field(ge=1)
    label: str = Field(min_length=2, max_length=80)
    fir_no: str = Field(min_length=1, max_length=80)
    report_type: str = "original"
    report_no: str | None = Field(default=None, max_length=40)
    report_date: date | None = None
    supplements_id: int | None = None
    known_from_summary_only: bool = False


class StatusIn(BaseModel):
    status: str = Field(max_length=20)
    other_charge_sheet_id: int | None = None
    note: str | None = Field(default=None, max_length=1000)


class IssueDecision(BaseModel):
    decision: str
    note: str | None = Field(default=None, max_length=1000)


class ReadingIn(BaseModel):
    chosen_reading: str = Field(min_length=1, max_length=200)


class PrintedIn(BaseModel):
    printed_page: int | None = Field(default=None, ge=0, le=99999)


class FactIn(BaseModel):
    span_id: int
    page_ref: int = Field(ge=1)
    value_as_written: str = Field(min_length=1, max_length=2000)
    values: dict[str, Any] = Field(default_factory=dict)
    supersedes: int | None = None


# --------------------------------------------------------------------------- report boundaries
@router.post("/cases/{case_id}/reports", status_code=201)
def add_report(case_id: int, body: ReportIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    open_case(conn, user, case_id)
    return review.add_report(conn, user, case_id, **body.model_dump())


@router.post("/extents/{extent_id}/confirm")
def confirm_boundary(extent_id: int, body: BoundaryIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    """A PERSON confirms where a report starts and ends (optionally correcting the pages)."""
    return review.confirm_boundary(conn, user, case_of(conn, user, "extent", extent_id), extent_id, body.start_page, body.end_page)


@router.post("/extents/{extent_id}/reject")
def reject_boundary(extent_id: int, body: ReasonIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, str]:
    review.reject_boundary(conn, user, case_of(conn, user, "extent", extent_id), extent_id, body.reason)
    return {"status": "rejected"}


# --------------------------------------------------------------------------- spans
@router.get("/books/{book_id}/spans")
def book_spans(book_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    case_of(conn, user, "book", book_id)
    return rows(conn, """SELECT s.*, c.name AS code_name, c.side, cs.label AS report_label, r.review_state, r.review_reasons FROM segment_span s
                         JOIN segment_code c ON c.code = s.code LEFT JOIN charge_sheet cs ON cs.id = s.charge_sheet_id
                         JOIN v_span_review r ON r.span_id = s.id
                         WHERE s.book_id = :b ORDER BY s.start_page, s.end_page DESC, s.id""", {"b": book_id})


@router.post("/books/{book_id}/spans", status_code=201)
def create_span(book_id: int, body: SpanIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    return review.create_span(conn, user, case_of(conn, user, "book", book_id), book_id=book_id, **body.model_dump())


@router.patch("/spans/{span_id}")
def update_span(span_id: int, body: SpanPatch, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    return review.update_span(conn, user, case_of(conn, user, "span", span_id), span_id, body.model_dump(exclude_unset=True))


@router.post("/spans/{span_id}/confirm")
def confirm_span(span_id: int, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    return review.confirm_span(conn, user, case_of(conn, user, "span", span_id), span_id)


@router.post("/spans/{span_id}/unconfirm")
def unconfirm_span(span_id: int, body: ReasonIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    return review.unconfirm_span(conn, user, case_of(conn, user, "span", span_id), span_id, body.reason or "")


@router.post("/spans/{span_id}/join")
def join_span(span_id: int, body: ReasonIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    return review.join_span(conn, user, case_of(conn, user, "span", span_id), span_id, body.reason)


@router.post("/spans/{span_id}/reject")
def reject_span(span_id: int, body: ReasonIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, str]:
    review.reject_span(conn, user, case_of(conn, user, "span", span_id), span_id, body.reason)
    return {"status": "rejected"}


# --------------------------------------------------------------------------- status board
@router.get("/cases/{case_id}/status-board")
def status_board(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Rows = the 33 required codes, columns = the reports. A cell with no status is 'to be decided': it is
    never shown as MISSING unless a person or a rule recorded MISSING."""
    open_case(conn, user, case_id)
    codes = rows(conn, "SELECT code, name, part_nos, in_form_column FROM segment_code WHERE family = 'M' AND is_required ORDER BY code")
    reports = rows(conn, """SELECT cs.id, cs.label, cs.report_type, cs.report_date, cs.known_from_summary_only,
                                   (SELECT string_agg(n.value, ', ' ORDER BY n.id) FROM charge_sheet_note n WHERE n.charge_sheet_id = cs.id AND n.kind = 'court_case_no') AS court_case_no FROM charge_sheet cs
                            JOIN fir f ON f.id = cs.fir_id WHERE f.case_id = :c ORDER BY cs.report_date NULLS LAST, cs.id""", {"c": case_id})
    cells = rows(conn, """
        SELECT st.charge_sheet_id, st.code, st.status, st.other_charge_sheet_id, o.label AS other_label, st.note, st.suggested_by, st.confirmed_by,
               (SELECT json_agg(json_build_object('span_id', s.id, 'book_id', s.book_id, 'start_page', s.start_page, 'end_page', s.end_page,
                                                  'confirmed', s.confirmed_by IS NOT NULL) ORDER BY s.book_id, s.start_page)
                  FROM segment_span s WHERE s.charge_sheet_id = st.charge_sheet_id AND s.code = st.code) AS spans
        FROM segment_status st JOIN charge_sheet cs ON cs.id = st.charge_sheet_id JOIN fir f ON f.id = cs.fir_id
        LEFT JOIN charge_sheet o ON o.id = st.other_charge_sheet_id WHERE f.case_id = :c""", {"c": case_id})
    counts: dict[str, int] = {}
    for c in cells:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    expected = len(codes) * len([r for r in reports if not r["known_from_summary_only"]])
    return {"codes": codes, "reports": reports, "cells": cells, "counts": counts,
            "expected_cells": expected, "decided_cells": len(cells), "to_be_decided": expected - len(cells)}


@router.put("/reports/{report_id}/status/{code}")
def set_status(report_id: int, code: str, body: StatusIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    return review.set_status(conn, user, case_of(conn, user, "report", report_id), report_id, code, body.status,
                             body.other_charge_sheet_id, body.note)


# --------------------------------------------------------------------------- issues and readings
@router.get("/cases/{case_id}/issues")
def issues(case_id: int, status: str = Query("open", pattern="^(open|resolved|rejected|all)$"), kind: str | None = Query(default=None, max_length=60),
           book_id: int | None = None, limit: int = Query(500, ge=1, le=2000), user: User = Depends(reader),
           conn: Connection = Depends(db)) -> dict[str, Any]:
    """One queue. Issues are returned grouped by page, so one fault that shows in two views appears once."""
    open_case(conn, user, case_id)
    items = rows(conn, """
        SELECT i.id, i.kind, i.severity, i.status, i.description, i.details, i.book_id, b.file_name, i.page_id, p.file_page, i.span_id,
               i.charge_sheet_id, i.created_at, i.created_by, i.resolved_by, i.resolved_at, i.resolution_note,
               (SELECT d.id FROM ocr_disagreement d WHERE d.issue_id = i.id LIMIT 1) AS disagreement_id,
               coalesce(pol.needs_person, i.severity = 'high') AS needs_person, pol.why AS policy_why
        FROM issue i LEFT JOIN page p ON p.id = i.page_id LEFT JOIN book b ON b.id = i.book_id
        LEFT JOIN issue_kind_policy pol ON pol.kind = i.kind
        WHERE i.case_id = :c AND (CAST(:st AS text) = 'all' OR i.status = :st) AND (CAST(:k AS text) IS NULL OR i.kind = :k)
          AND (CAST(:b AS int) IS NULL OR i.book_id = :b)
        ORDER BY coalesce(pol.needs_person, i.severity = 'high') DESC, (i.severity = 'high') DESC, i.book_id NULLS LAST, p.file_page NULLS LAST, i.id LIMIT :lim""",
                 {"c": case_id, "st": status, "k": kind, "b": book_id, "lim": limit})
    # D-31: a kind that waits for a person (the machine may be wrong) comes first; a finding about the papers themselves
    # is for the lawyer to read and blocks nothing
    kinds = rows(conn, """SELECT i.kind, count(*) AS n, bool_or(coalesce(pol.needs_person, i.severity = 'high')) AS needs_person
                          FROM issue i LEFT JOIN issue_kind_policy pol ON pol.kind = i.kind
                          WHERE i.case_id = :c AND i.status = 'open' GROUP BY i.kind ORDER BY 3 DESC, n DESC""", {"c": case_id})
    return {"items": items, "open_by_kind": kinds,
            "needing_person": sum(1 for i in items if i["needs_person"] and i["status"] == "open")}


@router.post("/issues/{issue_id}/resolve")
def resolve_issue(issue_id: int, body: IssueDecision, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    return review.resolve_issue(conn, user, case_of(conn, user, "issue", issue_id), issue_id, body.decision, body.note)


@router.post("/disagreements/{disagreement_id}/choose")
def choose_reading(disagreement_id: int, body: ReadingIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Choose (or type) the correct reading. The original OCR rows are never overwritten."""
    return review.choose_reading(conn, user, case_of(conn, user, "disagreement", disagreement_id), disagreement_id, body.chosen_reading)


@router.patch("/pages/{page_id}/printed-number")
def set_printed_number(page_id: int, body: PrintedIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    return review.set_printed_page(conn, user, case_of(conn, user, "page", page_id), page_id, body.printed_page)


# --------------------------------------------------------------------------- the 23 parts
@router.get("/facts/tables")
def fact_tables(_: User = Depends(reader), conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    return [{"table": t, "part": PART_OF_TABLE[t],
             "fields": [c for c in evidence.fact_columns(conn, t) if c["name"] not in evidence.PROOF_COLUMNS]} for t in EXTRACTION_TABLES]


@router.get("/cases/{case_id}/facts")
def fact_counts(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    open_case(conn, user, case_id)
    counts = rows(conn, "SELECT tbl, sum(rows_total) AS rows_total, sum(rows_confirmed) AS rows_confirmed FROM v_extraction_counts WHERE case_id = :c GROUP BY tbl", {"c": case_id})
    by = {c["tbl"]: c for c in counts}
    return [{"table": t, "part": PART_OF_TABLE[t], "rows_total": int(by[t]["rows_total"]) if t in by else 0,
             "rows_confirmed": int(by[t]["rows_confirmed"]) if t in by else 0} for t in EXTRACTION_TABLES]


@router.get("/cases/{case_id}/facts/{table}")
def facts(case_id: int, table: str, charge_sheet_id: int | None = None, include_superseded: bool = False,
          user: User = Depends(reader), conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    """Extracted values of one part. Each row carries its book, FILE page and the exact words it was read from, and
    `canonical_names`: for each column naming a person, place, bank, court, office or company, the corrected name of what
    it names (D-37). The column itself keeps the words as written."""
    open_case(conn, user, case_id)
    evidence.fact_columns(conn, table)                           # 404 unless the name is on the allow-list
    return canonical.attach(conn, table, rows(conn, f"""
        SELECT t.*, b.file_name, cs.label AS report_label FROM {table} t JOIN book b ON b.id = t.book_id
        LEFT JOIN charge_sheet cs ON cs.id = t.charge_sheet_id
        WHERE t.case_id = :c AND (CAST(:cs AS int) IS NULL OR t.charge_sheet_id = :cs) AND (:all OR t.superseded_by IS NULL)
        ORDER BY t.book_id, t.page_ref, t.id LIMIT 5000""", {"c": case_id, "cs": charge_sheet_id, "all": include_superseded}))


@router.post("/cases/{case_id}/facts/{table}", status_code=201)
def add_fact(case_id: int, table: str, body: FactIn, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    open_case(conn, user, case_id)
    return evidence.add_fact(conn, user, case_id, table, span_id=body.span_id, page_ref=body.page_ref,
                             value_as_written=body.value_as_written, values=body.values, supersedes=body.supersedes)


@router.post("/cases/{case_id}/facts/{table}/{fact_id}/confirm")
def confirm_fact(case_id: int, table: str, fact_id: int, user: User = Depends(reviewer), conn: Connection = Depends(db)) -> dict[str, Any]:
    open_case(conn, user, case_id)
    return evidence.confirm_fact(conn, user, case_id, table, fact_id)


@router.get("/cases/{case_id}/header-sources")
def header_sources(case_id: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    """Where each header field of each report / FIR was read (parts 3, 4, 6, 23)."""
    open_case(conn, user, case_id)
    return rows(conn, """SELECT s.*, b.file_name FROM fact_source s JOIN book b ON b.id = s.book_id
                         WHERE s.case_id = :c ORDER BY s.entity, s.entity_id, s.field, s.id""", {"c": case_id})
