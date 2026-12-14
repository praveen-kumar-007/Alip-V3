"""The pipeline runner and the job queue (architecture chapter 8, the gate rule; prompts Step 4 item 5).

No heavy work runs inside a web request: an upload only stores the file and queues a job. A worker
process (python -m app.worker) claims jobs from the PostgreSQL table `job` with FOR UPDATE SKIP LOCKED
(the same pattern ALIP v2 uses), so two workers never take the same job and a job survives a restart.

A book goes through two phases, with a person in between:

  phase 1 (automatic)   ingest -> ocr -> compare -> page_layer -> index -> boundaries -> duplicates -> segments -> chunks
  phase 2 (queued by itself when phase 1 ends; also on request)
                        extract -> seizure -> handover -> tally -> chunks
                        made from the SUGGESTED spans; every value is stored unconfirmed with its page and words.
                        The book then waits in state 'review': a person confirms boundaries, spans and values.
                        Only finishing a book still requires a person's confirmation of every page.

THE GATE RULE: a stage may start only when the checks of the stage before it are clean. Each stage has a
gate function that asks the database; a blocked gate stops the job, logs 'gate_blocked' with the reason and
leaves the book in review. Each stage runs in its own transaction and writes a job_event with its real
numbers, so the Jobs screen shows exactly what happened and how long it took.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
from collections.abc import Callable
from typing import Any

from sqlalchemy import Connection

from app.config import get_settings
from app.db.session import execute, one, rows, scalar, unit_of_work
from app.pipeline import (
    progress,
    s1_ingest,
    s2_ocr,
    s3_compare_ocr,
    s4_index,
    s4b_index_tally,
    s5_boundaries,
    s6_duplicates,
    s7_segments,
    s7b_heading_check,
    s7c_join_pages,
    s8_extract,
    s8b_llm,
    s8c_llm_review,
    s8d_form_lists,
    s9_seizure,
    s9b_memo_spans,
    s9c_people,
    s9d_entities,
    s9e_paper_copies,
    s10_handover,
    s10a_supplied_papers,
    s11_tally,
    s12b_doubts,
)
from app.pipeline.common import StageResult, get_book
from app.rag import chunking

log = logging.getLogger("alip.runner")

Gate = Callable[[Connection, dict[str, Any]], list[str]]
Stage = Callable[[Connection, dict[str, Any]], StageResult]


def _gate_pages(conn: Connection, book: dict[str, Any]) -> list[str]:
    n = scalar(conn, "SELECT count(*) FROM page WHERE book_id = :b", {"b": book["id"]})
    return [] if n == book["page_count"] else [f"{n} page rows for a book of {book['page_count']} pages"]


def _gate_images(conn: Connection, book: dict[str, Any]) -> list[str]:
    n = scalar(conn, "SELECT count(*) FROM page WHERE book_id = :b AND (image_path IS NULL OR image_hash IS NULL)", {"b": book["id"]})
    return [f"{n} pages have no rendered image"] if n else []


def _gate_readings(conn: Connection, book: dict[str, Any]) -> list[str]:
    n = scalar(conn, "SELECT count(*) FROM page p WHERE p.book_id = :b AND NOT EXISTS (SELECT 1 FROM page_ocr o WHERE o.page_id = p.id)", {"b": book["id"]})
    return [f"{n} pages have no reading at all"] if n else []


def _gate_report_identified(conn: Connection, book: dict[str, Any]) -> list[str]:
    """The parts are read from every span that belongs to a report, suggested or confirmed (user's decision of
    1 December 2026, docs/DECISIONS.md). So the only thing extraction needs is a report to file the values under."""
    if book["kind"] != "chargesheet":
        return []
    total = scalar(conn, "SELECT count(*) FROM charge_sheet_extent WHERE book_id = :b", {"b": book["id"]})
    return [] if total else ["no report has been identified in this book yet: add one on the Bundle screen"]


def _none(conn: Connection, book: dict[str, Any]) -> list[str]:
    return []


def _second_pass(conn: Connection, book: dict[str, Any]) -> StageResult:
    parts = s8b_llm.extract_parts(conn, book["id"])
    memos = s8b_llm.seizure_items(conn, book["id"])
    settled = s8b_llm.clear_settled_failures(conn, book["id"])
    return StageResult("llm_second_pass", {"parts": parts.stats, "seizure_memos": memos.stats, "failure_notices_no_longer_true_removed": settled},
                       warnings=parts.warnings + memos.warnings)


def _doubts_then_second_opinion(conn: Connection, book: dict[str, Any]) -> StageResult:
    found = s12b_doubts.run(conn, book["id"])
    opinion = s8c_llm_review.second_opinion(conn, book["id"])
    return StageResult("llm_doubts", {"doubts": found.stats, "second_opinion": opinion.stats}, warnings=opinion.warnings)


STAGES: dict[str, tuple[Gate, Stage]] = {
    "ingest": (_gate_pages, lambda c, b: s1_ingest.render_pages(c, b["id"])),
    "ocr": (_gate_images, lambda c, b: s2_ocr.run(c, b["id"])),
    "compare": (_gate_readings, lambda c, b: s3_compare_ocr.run(c, b["id"])),
    "page_layer": (_gate_readings, lambda c, b: s1_ingest.detect_page_layer(c, b["id"])),
    "index": (_none, lambda c, b: s4_index.run(c, b["id"])),
    "boundaries": (_none, lambda c, b: s5_boundaries.run(c, b["id"])),
    "duplicates": (_none, lambda c, b: s6_duplicates.run(c, b["id"])),
    "segments": (_none, lambda c, b: s7_segments.run(c, b["id"])),
    # a page's own printed heading beats a label the index, a memo reading or the model gave it (D-40); rules only
    "heading_check": (_none, lambda c, b: s7b_heading_check.run(c, b["id"])),
    # a page that only continues the page before it is one paper with it (D-50); rules only, and only before values are stored
    "join_pages": (_none, lambda c, b: s7c_join_pages.run(c, b["id"])),
    # the accused and witness lists of each charge sheet form checked against the form (D-50); rules only
    "form_lists": (_none, lambda c, b: s8d_form_lists.run(c, b["id"])),
    # a paper filed again with another charge sheet is a copy of the first, never a second paper (D-56); rules only
    "paper_copies": (_none, lambda c, b: s9e_paper_copies.run(c, b["id"])),
    "chunks": (_gate_readings, lambda c, b: chunking.build_book(c, b["id"])),
    "extract": (_gate_report_identified, lambda c, b: s8_extract.run(c, b["id"])),
    "seizure": (_none, lambda c, b: s9_seizure.run(c, b["id"])),
    "memo_spans": (_none, lambda c, b: s9b_memo_spans.run(c, b["id"])),               # rules only: one panchnama = one M23 span
    # the seizure list once more after the model's reading of the memos (5 December 2026): an article the rules and the
    # model each stored is kept once, and every machine row's fields are read again. Rules only.
    "seizure_tidy": (_none, lambda c, b: s9_seizure.run(c, b["id"])),
    "people": (_none, lambda c, b: s9c_people.run(c, b["case_id"])),                # rules only: names written short = one person (D-35)
    "entities": (_none, lambda c, b: s9d_entities.run(c, b["case_id"])),            # rules only: places, banks, courts, offices = one each (D-37)
    # an additional-documents file divided into whole papers by rules (D-39); only for a supplementary book; no model call
    "supplied_papers": (_none, lambda c, b: s10a_supplied_papers.run(c, b["id"])),
    "handover": (_none, lambda c, b: s10_handover.run(c, b["id"])),
    "tally": (_none, lambda c, b: s11_tally.run(c, b["case_id"])),
    "index_tally": (_none, lambda c, b: s4b_index_tally.run(c, b["case_id"])),      # rules only; needs no index to exist
    "doubts": (_none, lambda c, b: s12b_doubts.run(c, b["id"])),                    # rules only: where the machine is not sure (D-31)
    # Claude-assisted suggesters (user's decision of 30 Nov 2026). Each returns at once when the model is off.
    "llm_read": (_gate_readings, lambda c, b: s8b_llm.read_pages(c, b["id"])),
    "llm_segments": (_none, lambda c, b: s8b_llm.classify_pages(c, b["id"])),
    "llm_extract": (_gate_report_identified, lambda c, b: s8b_llm.extract_parts(c, b["id"])),
    "llm_seizure": (_none, lambda c, b: s8b_llm.seizure_items(c, b["id"])),
    "llm_sublists": (_gate_report_identified, lambda c, b: s8b_llm.extract_parts(c, b["id"], only_missing_sublists=True)),
    "llm_extract_all": (_gate_report_identified, lambda c, b: s8b_llm.extract_parts(c, b["id"], read_again=True)),   # on purpose only
    "llm_retry": (_gate_report_identified, lambda c, b: s8b_llm.extract_parts(c, b["id"], only_failed=True)),
    "tidy_parts": (_none, lambda c, b: s8b_llm.tidy_parts(c, b["id"])),      # no model call; also runs inside llm_extract
    # The second pass (2 December 2026): whatever the model failed on or never reached in this run is tried once more, by
    # itself, so that a passing fault (a network error, an answer cut off) does not wait for an operator. A paper already
    # read with success is not read again and not paid for again; with nothing left to do the stage makes no call.
    "llm_second_pass": (_gate_report_identified, lambda c, b: _second_pass(c, b)),
    # Where a check found a gap, the model is the second reader (2 December 2026): a doubted label is put to it once
    # more and corrected only on proof; an index line no rule could place is put to it with the list of papers.
    "llm_doubts": (_none, lambda c, b: _doubts_then_second_opinion(c, b)),
    "llm_index": (_none, lambda c, b: s8c_llm_review.locate_index_lines(c, b["case_id"])),
    "final_check": (_none, lambda c, b: s12b_doubts.run(c, b["id"])),               # the doubts again, after everything above
}
PHASES: dict[tuple[str, int], list[str]] = {
    ("chargesheet", 1): ["ingest", "ocr", "compare", "llm_read", "page_layer", "index", "boundaries", "duplicates", "segments", "llm_segments",
                         "heading_check", "join_pages", "chunks"],
    ("supplementary", 1): ["ingest", "ocr", "compare", "llm_read", "page_layer", "duplicates", "segments", "llm_segments", "chunks"],
    # In order: read the parts; read the seizure memos; put doubted labels to the model and correct on proof; read again
    # whatever failed, was never reached or was relabelled; the supplied papers and the tally; the police index, by rules
    # and then by the model for what the rules could not place; the doubts once more; the search index.
    ("chargesheet", 2): ["extract", "llm_extract", "seizure", "memo_spans", "llm_seizure", "llm_doubts", "llm_second_pass", "seizure_tidy", "heading_check", "form_lists", "paper_copies",
                         "people", "entities", "handover", "tally", "index_tally", "llm_index", "final_check", "chunks"],
    ("supplementary", 2): ["supplied_papers", "handover", "entities", "tally", "doubts", "chunks"],
}
# Phase 2 is queued by itself when phase 1 of a book ends (decisions D-18 and D-20): the parts, the seizure list, the
# supplied items and the tally are all made from the SUGGESTED spans, so a person sees values at once and confirms them
# afterwards. It is a job of its own, not more stages of phase 1: a retry of phase 1 re-makes the suggested spans,
# which it could not do once values rest on them.


# --------------------------------------------------------------------------- queue
def enqueue(conn: Connection, *, kind: str, case_id: int, created_by: str, book_id: int | None = None,
            payload: dict[str, Any] | None = None) -> int:
    row = one(conn, """INSERT INTO job (kind, case_id, book_id, payload, created_by) VALUES (:k, :c, :b, CAST(:p AS jsonb), :by) RETURNING id""",
              {"k": kind, "c": case_id, "b": book_id, "p": json.dumps(payload or {}), "by": created_by})
    assert row is not None
    return int(row["id"])


def claim(worker_id: str) -> dict[str, Any] | None:
    """Take the oldest runnable job. SKIP LOCKED: a job being claimed by another worker is passed over."""
    stale = get_settings().worker_stale_minutes
    with unit_of_work(f"system:{worker_id}") as conn:
        # a job whose worker died (no heartbeat) goes back to the queue, up to max_attempts
        execute(conn, """UPDATE job SET status = CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'queued' END,
                                        last_error = coalesce(last_error, '') || ' [worker stopped responding]', locked_by = NULL,
                                        finished_at = CASE WHEN attempts >= max_attempts THEN now() END
                         WHERE status = 'running' AND heartbeat_at < now() - make_interval(mins => :m)""", {"m": stale})
        return one(conn, """
            UPDATE job SET status = 'running', locked_by = :w, locked_at = now(), heartbeat_at = now(), attempts = attempts + 1
            WHERE id = (SELECT id FROM job WHERE status = 'queued' AND not_before <= now()
                        ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)
            RETURNING *""", {"w": worker_id})


def _event(job_id: int, stage: str, level: str, message: str, stats: dict[str, Any] | None = None) -> None:
    with unit_of_work("system:runner") as conn:
        execute(conn, "INSERT INTO job_event (job_id, stage, level, message, stats) VALUES (:j, :s, :l, :m, CAST(:st AS jsonb))",
                {"j": job_id, "s": stage, "l": level, "m": message[:2000], "st": json.dumps(stats or {}, default=str, ensure_ascii=False)})
        execute(conn, "UPDATE job SET stage = :s, heartbeat_at = now() WHERE id = :j", {"s": stage, "j": job_id})


def run_job(job: dict[str, Any]) -> str:
    """Run one claimed job to its end state. Returns the final status."""
    job_id = job["id"]
    # A stage can run for hours (OCR of a large book). The heartbeat is written by a small thread every 30 seconds
    # for as long as the job runs, so a live job is never mistaken for a dead one and handed to a second worker.
    stop_beat = threading.Event()

    def beat() -> None:
        while not stop_beat.wait(30):
            try:
                with unit_of_work("system:heartbeat") as c:
                    execute(c, "UPDATE job SET heartbeat_at = now() WHERE id = :j AND status = 'running'", {"j": job_id})
            except Exception:                                   # the next beat tries again  # noqa: S110
                pass

    threading.Thread(target=beat, daemon=True, name=f"heartbeat-{job_id}").start()
    try:
        return _run_job(job)
    finally:
        stop_beat.set()
        progress.clear()


def _run_job(job: dict[str, Any]) -> str:
    job_id = job["id"]
    try:
        if job["kind"] == "pipeline":
            status = _run_pipeline(job)
        elif job["kind"] == "retally":
            started = time.monotonic()
            _event(job_id, "tally", "started", "tally started")
            progress.begin(job_id, "tally")
            with unit_of_work("system:tally") as conn:
                result = s11_tally.run(conn, job["case_id"])
            _event(job_id, "tally", "ok", "tally ran again for the open items", {**result.stats, "seconds": round(time.monotonic() - started, 2)})
            status = "done"
        elif job["kind"] == "charge_sheets":
            status = _run_charge_sheets(job)
        elif job["kind"] == "seizure_check":
            # the seizure item check by rules R1-R9 (D-44): model calls are paid, so the job is never tried again by itself
            from app.pipeline import s13_seizure_check

            run_id = int(job["payload"]["run_id"])
            _event(job_id, "seizure_check", "started", "seizure item check started")
            started = time.monotonic()
            try:
                stats = s13_seizure_check.run(run_id, job_id)
            except Exception as exc:
                s13_seizure_check.mark_failed(run_id, f"{type(exc).__name__}: {exc}")
                raise
            _event(job_id, "seizure_check", "ok", "seizure item check finished", {**stats, "seconds": round(time.monotonic() - started, 2)})
            status = "done"
        elif job["kind"] == "verify":
            # every value read once more by the model (D-55): paid, so never tried again by itself
            from app.pipeline import s14_verify

            run_id = int(job["payload"]["run_id"])
            _event(job_id, "verify", "started", "checking every value again")
            started = time.monotonic()
            try:
                stats = s14_verify.run(run_id, job_id)
            except Exception as exc:
                s14_verify.mark_failed(run_id, f"{type(exc).__name__}: {exc}")
                raise
            _event(job_id, "verify", "ok", "every value checked again", {**stats, "seconds": round(time.monotonic() - started, 2)})
            status = "done"
        elif job["kind"] == "reindex":
            _event(job_id, "chunks", "started", "chunks started")
            progress.begin(job_id, "chunks")
            with unit_of_work("system:chunks") as conn:
                result = chunking.build_book(conn, job["book_id"])
            _event(job_id, "chunks", "ok", "search index rebuilt", result.stats)
            status = "done"
        else:
            raise RuntimeError(f"unknown job kind {job['kind']}")
    except Exception as exc:                                    # the job failed: record it; the worker carries on with others
        detail = f"{type(exc).__name__}: {exc}"
        log.error("job failed", extra={"job": job_id, "stage": job.get("stage")}, exc_info=exc)      # the traceback stays in the server log
        _event(job_id, job.get("stage") or "start", "failed", detail[:500])
        with unit_of_work("system:runner") as conn:
            retry = job["attempts"] < job["max_attempts"]
            execute(conn, """UPDATE job SET status = :st, last_error = :e, locked_by = NULL,
                             not_before = now() + make_interval(secs => :wait), finished_at = CASE WHEN CAST(:st AS text) = 'failed' THEN now() END WHERE id = :j""",
                    {"st": "queued" if retry else "failed", "e": detail[:2000], "wait": 30 * job["attempts"], "j": job_id})
            if not retry and job["book_id"]:
                execute(conn, "UPDATE book SET state = 'failed' WHERE id = :b AND state <> 'finished'", {"b": job["book_id"]})
                if job["kind"] == "pipeline" and int(job["payload"].get("phase", 1)) == 1 and not job["payload"].get("stages"):
                    _after_reading(conn, job, job["book_id"], read=False)     # a file that fails does not hold back the others of the upload
            elif not retry and job["kind"] == "charge_sheets":
                _read_on(conn, job["case_id"], job["created_by"])            # the rules' reading stands; the files are read on
        return "queued" if retry else "failed"
    with unit_of_work("system:runner") as conn:
        execute(conn, "UPDATE job SET status = :st, locked_by = NULL, finished_at = now(), last_error = NULL WHERE id = :j", {"st": status, "j": job_id})
    return status


def _run_pipeline(job: dict[str, Any]) -> str:
    phase = int(job["payload"].get("phase", 1))
    with unit_of_work("system:runner") as conn:
        book = get_book(conn, job["book_id"])
    if book["state"] == "finished":
        _event(job["id"], "start", "gate_blocked", "This book is marked finished. An administrator must reopen it before it is processed again.")
        return "done"
    with unit_of_work("system:runner") as conn:
        execute(conn, "UPDATE book SET state = 'processing' WHERE id = :b AND state <> 'finished'", {"b": book["id"]})
    stages = job["payload"].get("stages") or PHASES[(book["kind"], phase)]
    for name in stages:
        job["stage"] = name                                     # so that a failure is logged under the stage that failed
        gate, stage = STAGES[name]
        with unit_of_work("system:runner") as conn:
            book = get_book(conn, book["id"])
            reasons = gate(conn, book)
        if reasons:
            _event(job["id"], name, "gate_blocked", "This stage did not start: " + "; ".join(reasons), {"reasons": reasons})
            with unit_of_work("system:runner") as conn:
                execute(conn, "UPDATE book SET state = 'review' WHERE id = :b AND state <> 'finished'", {"b": book["id"]})
                if phase == 1 and not job["payload"].get("stages"):
                    _after_reading(conn, job, book["id"], read=False)
            return "waiting_review"
        _event(job["id"], name, "started", f"{name} started")
        progress.begin(job["id"], name, phase=phase, stages=stages)
        started = time.monotonic()
        with unit_of_work(f"system:{name}") as conn:
            result = stage(conn, book)
        level = "warn" if result.warnings else "ok"
        _event(job["id"], name, level, "; ".join(result.warnings) or f"{name} finished",
               {**result.stats, "seconds": round(time.monotonic() - started, 2)})
    with unit_of_work("system:runner") as conn:
        execute(conn, "UPDATE book SET state = 'review' WHERE id = :b AND state <> 'finished'", {"b": book["id"]})
        if phase == 2 or book["kind"] == "supplementary":
            # after any change of what was supplied, the tally runs again for the open items of the case
            open_items = scalar(conn, """SELECT count(*) FROM v_retally_queue q JOIN seized_item si ON si.id = q.seized_item_id
                                         JOIN seizure sz ON sz.id = si.seizure_id WHERE sz.case_id = :c""", {"c": book["case_id"]})
            execute(conn, "UPDATE job SET progress = progress || CAST(:p AS jsonb) WHERE id = :j", {"p": json.dumps({"retally_queue": open_items}), "j": job["id"]})
        if phase == 1 and not job["payload"].get("stages"):
            _after_reading(conn, job, book["id"])
        if phase == 2 and book["kind"] == "chargesheet" and not job["payload"].get("stages"):
            _verify_when_all_read(conn, job, book["case_id"], book["id"])
    # only the full reading of a file leaves something for a person to review; a re-run of named stages is just done
    return "waiting_review" if phase == 1 and not job["payload"].get("stages") else "done"


def _after_reading(conn: Connection, job: dict[str, Any], book_id: int, read: bool = True) -> None:
    """A file has been read. An additional-documents file is read on at once. A charge sheet file waits until every charge
    sheet file of the upload has been read: then the charge sheets are worked out from all of them together (D-49), and
    only then are accused, witnesses and the rest stored, each under its own charge sheet."""
    from app import llm

    book = one(conn, "SELECT kind, case_id FROM book WHERE id = :b", {"b": book_id})
    if book is None:
        return
    if book["kind"] != "chargesheet" or not llm.enabled():
        if read:
            enqueue(conn, kind="pipeline", case_id=book["case_id"], book_id=book_id, created_by=job["created_by"], payload={"phase": 2, "auto": True})
        return
    wait = get_settings().charge_sheets_wait_seconds
    if not execute(conn, "UPDATE job SET not_before = now() + make_interval(secs => :w) WHERE case_id = :c AND kind = 'charge_sheets' AND status = 'queued'",
                   {"c": book["case_id"], "w": wait}):
        j = enqueue(conn, kind="charge_sheets", case_id=book["case_id"], created_by=job["created_by"])
        execute(conn, "UPDATE job SET not_before = now() + make_interval(secs => :w), max_attempts = 2 WHERE id = :j", {"w": wait, "j": j})


def _verify_when_all_read(conn: Connection, job: dict[str, Any], case_id: int, book_id: int) -> None:
    """When the last file of an upload has been read to the end, every value it gave is read once more (D-55)."""
    from app import llm
    from app.pipeline import s14_verify

    if not (llm.enabled() and get_settings().verify_after_upload):
        return
    busy = scalar(conn, """SELECT count(*) FROM job WHERE case_id = :c AND id <> :j AND status IN ('queued', 'running')
                           AND (kind IN ('charge_sheets', 'verify') OR (kind = 'pipeline' AND book_id IN (SELECT id FROM book WHERE kind = 'chargesheet')))""", {"c": case_id, "j": job["id"]})
    if not busy:
        s14_verify.start(conn, case_id, job["created_by"], "new", just_read=book_id)


def _still_to_read(conn: Connection, case_id: int) -> int:
    return int(scalar(conn, """SELECT count(*) FROM job j JOIN book b ON b.id = j.book_id WHERE j.case_id = :c AND j.kind = 'pipeline' AND b.kind = 'chargesheet'
                               AND j.status IN ('queued', 'running') AND coalesce(j.payload ->> 'phase', '1') = '1' AND j.payload ->> 'stages' IS NULL""", {"c": case_id}) or 0)


def _read_on(conn: Connection, case_id: int, by: str) -> int:
    """Queue the second part (accused, witnesses, seizures ...) of every charge sheet file that waits."""
    from app.pipeline.s5b_charge_sheets import waiting_books

    waiting = waiting_books(conn, case_id)
    for b in waiting:
        enqueue(conn, kind="pipeline", case_id=case_id, book_id=b["id"], created_by=by, payload={"phase": 2, "auto": True})
    return len(waiting)


def _run_charge_sheets(job: dict[str, Any]) -> str:
    from app.pipeline import s5b_charge_sheets

    job["stage"] = "charge_sheets"
    with unit_of_work("system:runner") as conn:
        left = _still_to_read(conn, job["case_id"])
    if left:                                                 # the last of them starts this again
        _event(job["id"], "charge_sheets", "ok", f"{left} more charge sheet file(s) still being read: the charge sheets are worked out when all are read")
        return "done"
    _event(job["id"], "charge_sheets", "started", "working out which charge sheets the files hold")
    progress.begin(job["id"], "charge_sheets")
    started = time.monotonic()
    stats = s5b_charge_sheets.run(job["case_id"])
    with unit_of_work("system:runner") as conn:
        stats["files_read_on"] = _read_on(conn, job["case_id"], job["created_by"])
    _event(job["id"], "charge_sheets", "ok", "the charge sheets of the files were worked out", {**stats, "seconds": round(time.monotonic() - started, 2)})
    return "done"


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def run_pending(limit: int = 100) -> list[tuple[int, str]]:
    """Run queued jobs in this process until none is left. Used by tests and by `python -m app.cli run-jobs`."""
    done = []
    for _ in range(limit):
        job = claim(worker_id())
        if job is None:
            break
        done.append((job["id"], run_job(job)))
    return done


def job_view(conn: Connection, job_id: int) -> dict[str, Any] | None:
    job = one(conn, "SELECT * FROM job WHERE id = :j", {"j": job_id})
    if job:
        job["events"] = rows(conn, "SELECT at, stage, level, message, stats FROM job_event WHERE job_id = :j ORDER BY id", {"j": job_id})
    return job
