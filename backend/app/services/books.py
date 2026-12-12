"""Cases and books: creating a case, taking in an uploaded PDF, marking a book finished.

Upload does only the cheap, certain things inside the request (prompts Step 4): store the file untouched,
record its SHA-256, refuse the same file twice in one case, create one page row per page. Everything slow
(rendering, OCR ...) is queued for the worker.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import psycopg.errors
from sqlalchemy import Connection
from sqlalchemy.exc import IntegrityError

from app.core import storage
from app.core.audit import audit
from app.core.security import User
from app.db.session import execute, one
from app.pipeline import runner


class Refused(Exception):
    """A request the rules do not allow. `reason` is safe to show; `rule` names the rule that refused it."""

    def __init__(self, reason: str, rule: str | None = None, status: int = 409) -> None:
        super().__init__(reason)
        self.reason, self.rule, self.status = reason, rule, status


def create_case(conn: Connection, user: User, label: str, court: str | None, notes: str | None) -> dict[str, Any]:
    label = " ".join(label.split())
    if not 2 <= len(label) <= 120:
        raise Refused("The case label must be 2 to 120 characters.", status=422)
    try:
        with conn.begin_nested():
            case = one(conn, "INSERT INTO court_case (label, court, notes, created_by) VALUES (:l, :c, :n, :by) RETURNING *",
                       {"l": label, "c": court, "n": notes, "by": user.username})
    except IntegrityError as exc:
        raise Refused(f"A case labelled “{label}” already exists.", "court_case_label_key") from exc
    assert case is not None
    execute(conn, "INSERT INTO case_member (case_id, user_id, added_by) VALUES (:c, :u, :by)", {"c": case["id"], "u": user.id, "by": user.username})
    audit(conn, actor=user.username, actor_role=user.role, action="case.create", entity="court_case", entity_id=case["id"], case_id=case["id"], after=case)
    return case


def create_book(conn: Connection, user: User, *, case_id: int, kind: str, stored: storage.StoredFile, file_name: str,
                received_on: date | None = None, for_charge_sheet_id: int | None = None, charge_sheets: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Register an uploaded PDF as a NEW book and queue its processing. The temp file is consumed either way.
    `charge_sheets`: which charge sheets the file holds, said by the person who uploads it (D-48)."""
    try:
        if kind == "supplementary":
            # refused here with a clear message; the database refuses it too (core CHECK book_check)
            if received_on is None or for_charge_sheet_id is None:
                raise Refused("A supplementary upload needs the date received and the report it is for.", "book_check", 422)
            if received_on > date.today():
                raise Refused("The date received cannot be in the future.", status=422)
            owner = one(conn, "SELECT f.case_id FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE cs.id = :id", {"id": for_charge_sheet_id})
            if owner is None or owner["case_id"] != case_id:
                raise Refused("The report chosen does not belong to this case.", status=422)
        elif kind != "chargesheet":
            raise Refused("Unknown kind of book.", status=422)
        if one(conn, "SELECT 1 AS x FROM book WHERE case_id = :c AND sha256 = :h", {"c": case_id, "h": stored.sha256}):
            raise Refused("This exact file was already uploaded for this case (same SHA-256). It was not stored again.",
                          "book_case_id_sha256_key")
        display = storage.safe_display_name(file_name)
        try:
            with conn.begin_nested():
                book = one(conn, """
                    INSERT INTO book (case_id, kind, file_name, sha256, page_count, received_on, for_charge_sheet_id,
                                      storage_path, size_bytes, uploaded_by)
                    VALUES (:c, :k, :f, :h, :n, :r, :cs, :p, :size, :by) RETURNING *""",
                           {"c": case_id, "k": kind, "f": display, "h": stored.sha256, "n": stored.page_count,
                            "r": received_on if kind == "supplementary" else None,
                            "cs": for_charge_sheet_id if kind == "supplementary" else None,
                            "p": f"{case_id}/{stored.sha256}.pdf", "size": stored.size_bytes, "by": user.username})
        except IntegrityError as exc:                           # two uploads of one file racing each other
            if isinstance(exc.orig, psycopg.errors.UniqueViolation):
                raise Refused("This exact file was already uploaded for this case.", "book_case_id_sha256_key") from exc
            raise
        assert book is not None
        execute(conn, "INSERT INTO page (book_id, file_page) SELECT :b, g FROM generate_series(1, :n) g", {"b": book["id"], "n": stored.page_count})
        said = None
        if charge_sheets and kind == "chargesheet":               # before the file is kept: a mistake here refuses the whole upload
            from app.services.charge_sheets import declare

            said = declare(conn, user, case_id, book["id"], charge_sheets)
        storage.commit_original(stored, case_id)
        job_id = runner.enqueue(conn, kind="pipeline", case_id=case_id, book_id=book["id"], created_by=user.username, payload={"phase": 1})
        audit(conn, actor=user.username, actor_role=user.role, action="book.upload", entity="book", entity_id=book["id"], case_id=case_id,
              after={"kind": kind, "file_name": display, "sha256": stored.sha256, "page_count": stored.page_count,
                     "size_bytes": stored.size_bytes, "received_on": received_on, "for_charge_sheet_id": for_charge_sheet_id, "job_id": job_id})
        return {**book, "job_id": job_id, "charge_sheets": said["charge_sheets"] if said else None}
    except BaseException:
        storage.discard(stored)
        raise


def continue_book(conn: Connection, user: User, book: dict[str, Any]) -> int:
    """Queue phase 2 (extraction, seizure list, supplied items, tally) after the person's review."""
    if book["state"] == "finished":
        raise Refused("This book is marked finished. An administrator must reopen it before it is processed again.")
    if one(conn, "SELECT 1 AS x FROM job WHERE book_id = :b AND status IN ('queued','running')", {"b": book["id"]}):
        raise Refused("A job for this book is already queued or running.")
    job_id = runner.enqueue(conn, kind="pipeline", case_id=book["case_id"], book_id=book["id"], created_by=user.username, payload={"phase": 2})
    audit(conn, actor=user.username, actor_role=user.role, action="book.continue", entity="book", entity_id=book["id"], case_id=book["case_id"], after={"job_id": job_id})
    return job_id


def finish_book(conn: Connection, user: User, book: dict[str, Any]) -> dict[str, Any]:
    """Mark a book finished. The DATABASE decides (trigger book_finish_gate); this code cannot go around it."""
    from sqlalchemy.exc import DBAPIError

    try:
        with conn.begin_nested():
            execute(conn, "UPDATE book SET state = 'finished', finished_by = :u WHERE id = :b", {"u": user.username, "b": book["id"]})
    except DBAPIError as exc:
        raise Refused(str(exc.orig).split("\n")[0], "book_finish_gate") from exc
    audit(conn, actor=user.username, actor_role=user.role, action="book.finish", entity="book", entity_id=book["id"], case_id=book["case_id"],
          before={"state": book["state"]}, after={"state": "finished"})
    out = one(conn, "SELECT * FROM book WHERE id = :b", {"b": book["id"]})
    assert out is not None
    return out


def reopen_book(conn: Connection, user: User, book: dict[str, Any], reason: str) -> None:
    execute(conn, "UPDATE book SET state = 'review', finished_at = NULL, finished_by = NULL WHERE id = :b", {"b": book["id"]})
    audit(conn, actor=user.username, actor_role=user.role, action="book.reopen", entity="book", entity_id=book["id"], case_id=book["case_id"],
          before={"state": book["state"], "finished_by": book["finished_by"]}, after={"state": "review", "reason": reason})
