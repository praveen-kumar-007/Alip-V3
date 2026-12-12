"""How far a running job has got, written where the Processing screen can read it while the stage is still running.

A stage runs in ONE transaction, so nothing it writes is visible to anybody else until it ends: during the OCR of a
large book the database would show "0 pages read" for an hour. The count is therefore written to `job.progress`
through a SEPARATE short transaction, at most once every two seconds. It is a display aid only: no rule and no
gate reads it, and a failure to write it never stops the stage.

The runner calls `begin` before each stage and `clear` after the job; a stage calls `tick(done, total, unit)` from
its loop. Called outside a job (tests, the command line) `tick` does nothing.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import UTC, datetime
from typing import Any

from app.db.session import execute, unit_of_work

_state = threading.local()
MIN_SECONDS_BETWEEN_WRITES = 2.0


def _write(job_id: int, patch: dict[str, Any]) -> None:
    try:
        with unit_of_work("system:progress") as conn:
            execute(conn, "UPDATE job SET progress = progress || CAST(:p AS jsonb), heartbeat_at = now() WHERE id = :j",
                    {"p": json.dumps(patch), "j": job_id})
    except Exception:                                           # a display aid must never fail the stage  # noqa: S110
        pass


def begin(job_id: int, stage: str, *, phase: int | None = None, stages: list[str] | None = None) -> None:
    """A stage starts: no count yet. The earlier stage's count is replaced."""
    _state.job_id, _state.stage, _state.last = job_id, stage, 0.0
    patch: dict[str, Any] = {"stage": stage, "stage_started_at": datetime.now(UTC).isoformat(), "done": None, "total": None, "unit": None}
    if phase is not None:
        patch["phase"] = phase
    if stages is not None:
        patch["stages"] = stages
    _write(job_id, patch)


def tick(done: int, total: int, unit: str = "pages") -> None:
    """`done` of `total` units of the current stage are finished."""
    job_id = getattr(_state, "job_id", None)
    if job_id is None:
        return
    now = time.monotonic()
    if done < total and now - _state.last < MIN_SECONDS_BETWEEN_WRITES:
        return
    _state.last = now
    _write(job_id, {"stage": _state.stage, "done": int(done), "total": int(total), "unit": unit})


def clear() -> None:
    _state.job_id = None
