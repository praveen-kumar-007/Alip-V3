"""The background worker: `python -m app.worker`.

Claims one job at a time from the queue and runs it. OCR and embeddings are CPU-heavy and the target server
has about 4 vCPU and no GPU (unverified: see docs/ENVIRONMENT.md), so one worker process runs one job at a
time; start a second container only after measuring that memory allows it.
On SIGTERM / Ctrl-C it finishes the job it is running and then stops. If the container is killed before that, the
job is found without a heartbeat after ALIP_WORKER_STALE_MINUTES and queued again; every stage is safe to repeat.
"""

from __future__ import annotations

import logging
import signal
import time

from app.config import get_settings
from app.logging_setup import configure_logging
from app.pipeline.runner import claim, run_job, worker_id

log = logging.getLogger("alip.worker")
_stop = False


def _ask_to_stop(*_: object) -> None:
    global _stop
    _stop = True


def main() -> None:
    configure_logging()
    signal.signal(signal.SIGTERM, _ask_to_stop)
    signal.signal(signal.SIGINT, _ask_to_stop)
    me, poll = worker_id(), get_settings().worker_poll_seconds
    log.info("worker started", extra={"worker": me})
    while not _stop:
        try:
            job = claim(me)
        except Exception:
            log.exception("could not reach the queue; retrying")
            time.sleep(poll * 5)
            continue
        if job is None:
            time.sleep(poll)
            continue
        log.info("job claimed", extra={"job": job["id"], "kind": job["kind"], "book": job["book_id"]})
        status = run_job(job)
        log.info("job ended", extra={"job": job["id"], "status": status})
    log.info("worker stopped")


if __name__ == "__main__":
    main()
