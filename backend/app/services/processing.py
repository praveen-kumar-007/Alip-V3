"""The Processing screen: for every job, the stage it is in and how much of it is done.

Two different numbers are given and they must not be confused:

* the STAGE count (`stage_done` of `stage_total` pages, spans or memos) is exact: the stage reports it as it works;
* the JOB percentage is the stages already finished plus that share of the current one, each stage counted by its
  usual share of the time (WEIGHTS below). It says how far the job is, not how many minutes are left.

`eta_seconds` is for the rest of the current stage only, from its own speed so far. It is an estimate.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection

from app.db.session import one, rows
from app.pipeline.runner import PHASES

# Usual share of the time, measured roughly on the server's first runs (OCR dominates). Display only.
WEIGHTS = {"ingest": 8, "ocr": 60, "compare": 4, "llm_read": 8, "page_layer": 1, "index": 1, "boundaries": 1, "duplicates": 2,
           "segments": 2, "llm_segments": 6, "chunks": 7, "extract": 5, "llm_extract": 30, "seizure": 3, "llm_seizure": 10,
           "handover": 3, "tally": 5, "tidy_parts": 1, "llm_sublists": 15, "llm_retry": 5, "llm_extract_all": 30, "index_tally": 1, "memo_spans": 1,
           "doubts": 1, "llm_doubts": 2, "llm_second_pass": 3, "llm_index": 2, "final_check": 1, "seizure_tidy": 1, "people": 1, "entities": 1, "supplied_papers": 1, "heading_check": 1, "join_pages": 1, "form_lists": 1, "paper_copies": 1, "verify": 3}
LABELS = {"ingest": "Splitting the file into page images", "ocr": "Reading every page (OCR, two engines)",
          "compare": "Comparing the two readings", "llm_read": "Third reading of hard pages (language model)",
          "page_layer": "Finding the printed page numbers", "index": "Reading the index", "boundaries": "Finding where each report starts",
          "duplicates": "Linking duplicate pages", "segments": "Labelling the segments", "llm_segments": "Suggesting labels for unlabelled pages (language model)",
          "chunks": "Building the search index", "extract": "Extracting the parts", "llm_extract": "Extracting the parts (language model)",
          "seizure": "Reading the seizure list", "llm_seizure": "Reading the seizure list (language model)",
          "handover": "Listing what was supplied", "tidy_parts": "Joining the pieces of each statement",
          "index_tally": "Looking for each paper of the index in the files",
          "memo_spans": "Making each panchnama one block of pages",
          "llm_extract_all": "Reading every paper again (language model, on request)",
          "llm_retry": "Reading again the papers the language model failed on",
          "llm_sublists": "Reading the persons named and the listed articles (language model)", "tally": "Tallying seized against supplied",
          "doubts": "Checking the labels for conflicts", "llm_doubts": "Second opinion on doubtful labels (language model)",
          "llm_second_pass": "Reading again what failed or was not reached (language model)",
          "llm_index": "Placing the index lines the rules could not (language model)", "final_check": "Final check of the labels",
          "seizure_tidy": "Keeping each seized article once", "people": "Grouping the names of each person",
          "entities": "Grouping the places, banks, courts and offices",
          "supplied_papers": "Dividing the additional documents into whole papers",
          "heading_check": "Checking each label against the page's own heading",
          "join_pages": "Keeping each paper whole",
          "form_lists": "Checking the accused and the witnesses against the form",
          "paper_copies": "Linking the copies of the same paper",
          "verify": "Checking every value again against its page (Claude, high effort)",
          "charge_sheets": "Working out the main and supplementary charge sheets from all the files together (Claude Opus)",
          "seizure_check": "Checking articles by the rules R1-R9: Claude Opus reads every page of the case, memo by memo, then each article again"}
DEFAULT_WEIGHT = 1


def _label(name: str) -> str:
    """A stage this screen has no words for is shown by its own name, never a crash (5 December 2026: a stage added to
    the pipeline but not to these lists made the whole Processing screen fail)."""
    return LABELS.get(name, name.replace("_", " ").capitalize())
STALLED_AFTER_SECONDS = 120


def _stages_of(job: dict[str, Any]) -> list[str]:
    if job["kind"] == "retally":
        return ["tally"]
    if job["kind"] == "reindex":
        return ["chunks"]
    if job["kind"] == "charge_sheets":
        return ["charge_sheets"]
    if job["kind"] == "verify":
        return ["verify"]
    if job["kind"] == "seizure_check":
        return ["seizure_check"]                 # one stage: it reads no page again (D-44)
    named = job["payload"].get("stages") or job["progress"].get("stages")
    if named:
        return list(named)
    return PHASES.get((job["book_kind"] or "chargesheet", int(job["payload"].get("phase", 1))), [])


def _view(job: dict[str, Any], events: list[dict[str, Any]], now: datetime, queue_position: int | None) -> dict[str, Any]:
    names = _stages_of(job)
    progress = job["progress"]
    # The same stage name can occur once in each phase but only once in a job, so the last event of a stage decides.
    last: dict[str, dict[str, Any]] = {}
    for ev in events:
        last[ev["stage"]] = ev
    running = job["status"] == "running"
    ended_well = job["status"] in ("waiting_review", "done")
    stages, done_weight, current_fraction = [], 0.0, 0.0
    blocked = any(ev["level"] == "gate_blocked" for ev in events)
    for name in names:
        e = last.get(name)
        level = e["level"] if e else None
        if level in ("ok", "warn"):
            status = "done" if level == "ok" else "warn"
        elif level == "failed":
            status = "failed"
        elif level == "gate_blocked":
            status = "blocked"
        elif level == "started" and running:
            status = "running"
        else:
            status = "waiting"
        if status in ("done", "warn"):
            done_weight += WEIGHTS.get(name, DEFAULT_WEIGHT)
        stages.append({"name": name, "label": _label(name), "status": status, "weight": WEIGHTS.get(name, DEFAULT_WEIGHT),
                       "seconds": (e["stats"] or {}).get("seconds") if e and status in ("done", "warn") else None,
                       "message": e["message"] if e and status in ("warn", "failed", "blocked") else None})
    stage = job["stage"] if running else None
    counted = running and progress.get("stage") == stage and progress.get("total") is not None
    stage_done = int(progress["done"] or 0) if counted else None
    stage_total = int(progress["total"]) if counted else None
    stage_percent = None
    if counted and stage_total is not None and stage_done is not None:
        stage_percent = 100.0 if stage_total == 0 else round(100.0 * stage_done / stage_total, 1)
        current_fraction = stage_percent / 100.0
    started_at = None
    if running and progress.get("stage") == stage and progress.get("stage_started_at"):
        started_at = datetime.fromisoformat(progress["stage_started_at"])
    elapsed = max(0, int((now - started_at).total_seconds())) if started_at else None
    eta = None
    if elapsed is not None and stage_done and stage_total and stage_done < stage_total:
        eta = int(elapsed / stage_done * (stage_total - stage_done))
    total_weight = sum(WEIGHTS.get(n, DEFAULT_WEIGHT) for n in names) or 1
    if ended_well and not blocked:
        percent = 100.0
    else:
        percent = round(100.0 * (done_weight + (WEIGHTS.get(stage or "", 0) * current_fraction)) / total_weight, 1)
    beat_age = int((now - job["heartbeat_at"]).total_seconds()) if running and job["heartbeat_at"] else None
    return {
        "id": job["id"], "kind": job["kind"], "status": job["status"], "case_id": job["case_id"], "case_label": job["case_label"],
        "book_id": job["book_id"], "file_name": job["file_name"], "book_kind": job["book_kind"], "page_count": job["page_count"],
        "phase": int(job["payload"].get("phase", 1)) if job["kind"] == "pipeline" else None,
        "created_by": job["created_by"], "created_at": job["created_at"], "started_at": job["locked_at"], "finished_at": job["finished_at"],
        "heartbeat_at": job["heartbeat_at"] if running else None, "heartbeat_age_seconds": beat_age,
        "stalled": beat_age is not None and beat_age > STALLED_AFTER_SECONDS,
        "attempts": job["attempts"], "max_attempts": job["max_attempts"], "last_error": job["last_error"], "queue_position": queue_position,
        "percent": percent, "stage": stage, "stage_label": LABELS.get(stage) if stage else None,
        "stage_done": stage_done, "stage_total": stage_total, "stage_unit": progress.get("unit") if counted else None,
        "stage_percent": stage_percent, "stage_started_at": started_at, "stage_elapsed_seconds": elapsed, "eta_seconds": eta,
        "stages": stages,
    }


def overview(conn: Connection, *, user_id: int, is_admin: bool) -> dict[str, Any]:
    scope = {"admin": is_admin, "u": user_id}
    mine = "(SELECT c.id FROM court_case c WHERE :admin OR EXISTS (SELECT 1 FROM case_member m WHERE m.case_id = c.id AND m.user_id = :u))"
    select = f"""SELECT j.id, j.kind, j.status, j.stage, j.case_id, c.label AS case_label, j.book_id, b.file_name, b.kind AS book_kind,
                        b.page_count, j.payload, j.progress, j.created_by, j.created_at, j.locked_at, j.finished_at, j.heartbeat_at,
                        j.attempts, j.max_attempts, j.last_error
                 FROM job j JOIN court_case c ON c.id = j.case_id LEFT JOIN book b ON b.id = j.book_id WHERE j.case_id IN {mine}"""
    active = rows(conn, select + " AND j.status IN ('running', 'queued') ORDER BY (j.status = 'running') DESC, j.created_at, j.id", scope)
    recent = rows(conn, select + " AND j.status NOT IN ('running', 'queued') ORDER BY j.id DESC LIMIT 30", scope)
    jobs = active + recent
    events: dict[int, list[dict[str, Any]]] = {}
    if jobs:
        for e in rows(conn, "SELECT job_id, stage, level, message, stats FROM job_event WHERE job_id = ANY(:ids) ORDER BY id", {"ids": [j["id"] for j in jobs]}):
            events.setdefault(e["job_id"], []).append(e)
    # the place in the queue counts every queued job on the server, not only this user's: that is the real wait
    ahead = {r["id"]: int(r["pos"]) for r in rows(
        conn, "SELECT id, row_number() OVER (ORDER BY created_at, id) AS pos FROM job WHERE status = 'queued'")}
    now = datetime.now(UTC)
    summary = one(conn, f"""
        SELECT count(*) FILTER (WHERE status = 'running') AS running, count(*) FILTER (WHERE status = 'queued') AS queued,
               count(*) FILTER (WHERE status = 'waiting_review') AS waiting_review, count(*) FILTER (WHERE status = 'failed') AS failed,
               count(*) FILTER (WHERE status = 'done' AND finished_at > now() - interval '24 hours') AS done_last_24h
        FROM job WHERE case_id IN {mine}""", scope)
    return {"now": now, "summary": summary,
            "jobs": [_view(j, events.get(j["id"], []), now, ahead.get(j["id"]) if j["status"] == "queued" else None) for j in jobs]}
