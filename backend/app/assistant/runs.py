"""An answer of Ask ALIP as a job of the server (as in v2): a thread writes it whatever the page does; the page follows it.

    assistant_message    status 'running' -> ok | blocked | error | stopped; heartbeat_at; stop_requested
    assistant_run_event  what the answer has done so far, in order (replayed to a page that comes back)

    Run(message_id, cancel)   the job's side: emit(event) stores it; a watcher beats the heart and sees Stop
    follow(message_id, after) Server-Sent Events for a page: replays what was stored, then follows to the end
    settle_dead()             a 'running' answer whose job is gone (server restarted) is kept as 'stopped'
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Iterator
from typing import Any

from app.db.session import execute, get_engine, one, rows

log = logging.getLogger("alip.assistant")
HEARTBEAT_EVERY = 4.0
DEAD_AFTER = 45
FLUSH_EVERY = 0.4


def _q(sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    with get_engine().begin() as conn:
        return rows(conn, sql, params)


def _one(sql: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
    with get_engine().begin() as conn:
        return one(conn, sql, params)


def _x(sql: str, params: dict[str, Any] | None = None) -> None:
    with get_engine().begin() as conn:
        execute(conn, sql, params)


def sse(event: dict[str, Any], seq: int | None = None) -> str:
    head = f"id: {seq}\n" if seq is not None else ""
    return f"{head}event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


class Run:
    def __init__(self, message_id: int, cancel: threading.Event) -> None:
        self.mid = message_id
        self.cancel = cancel
        self.seq = 0
        self._text = ""
        self._last_flush = time.monotonic()
        self._lock = threading.Lock()
        self._done = threading.Event()
        threading.Thread(target=self._watch, name=f"assistant-watch-{message_id}", daemon=True).start()

    def _store(self, kind: str, body: dict[str, Any]) -> None:
        self.seq += 1
        _x("INSERT INTO assistant_run_event (message_id, seq, kind, body) VALUES (:m, :s, :k, CAST(:b AS jsonb))",
           {"m": self.mid, "s": self.seq, "k": kind, "b": json.dumps(body, ensure_ascii=False, default=str)})

    def _flush_text(self) -> None:
        if self._text:
            body, self._text = self._text, ""
            self._store("delta", {"text": body})
        self._last_flush = time.monotonic()

    def emit(self, ev: dict[str, Any]) -> None:
        with self._lock:
            if ev["type"] == "delta":
                self._text += ev["text"]
                if time.monotonic() - self._last_flush >= FLUSH_EVERY:
                    self._flush_text()
                return
            self._flush_text()
            self._store(ev["type"], {k: v for k, v in ev.items() if k != "type"})

    def _watch(self) -> None:
        beat = 0.0
        while not self._done.wait(0.5):
            try:
                with self._lock:
                    if self._text and time.monotonic() - self._last_flush >= FLUSH_EVERY:
                        self._flush_text()
                if time.monotonic() - beat >= HEARTBEAT_EVERY:
                    beat = time.monotonic()
                    _x("UPDATE assistant_message SET heartbeat_at = now() WHERE id = :m", {"m": self.mid})
                row = _one("SELECT stop_requested FROM assistant_message WHERE id = :m", {"m": self.mid})
                if row and row["stop_requested"]:
                    self.cancel.set()
            except Exception:
                log.exception("assistant run watcher")

    def finish(self) -> None:
        with self._lock:
            try:
                self._flush_text()
            except Exception:
                log.exception("assistant run: last text not stored")
        self._done.set()


def final_event(row: dict[str, Any]) -> dict[str, Any]:
    return {"type": "final", "message_id": row["id"], "content": row["content"], "status": row["status"],
            "citations": row["citations"] or {}, "tools": len(row["tools"] or []), "latency_ms": row["latency_ms"], "depth": row["depth"]}


def _partial(mid: int) -> str:
    out = ""
    for r in _q("SELECT kind, body FROM assistant_run_event WHERE message_id = :m AND kind IN ('delta', 'reset') ORDER BY seq", {"m": mid}):
        out = "" if r["kind"] == "reset" else out + (r["body"] or {}).get("text", "")
    return out


def settle_dead(mid: int | None = None) -> int:
    found = _q(f"""SELECT id FROM assistant_message WHERE role = 'assistant' AND status = 'running'
                    AND coalesce(heartbeat_at, created_at) < now() - interval '{DEAD_AFTER} seconds'
                    AND (CAST(:m AS int) IS NULL OR id = :m)""", {"m": mid})
    for r in found:
        partial = _partial(r["id"])
        _x("UPDATE assistant_message SET content = :c, status = :s WHERE id = :m AND status = 'running'",
           {"c": partial, "s": "stopped" if partial.strip() else "error", "m": r["id"]})
    return len(found)


def follow(mid: int, after: int = 0) -> Iterator[str]:
    seq = after
    quiet = time.monotonic()
    while True:
        found = _q("SELECT seq, kind, body FROM assistant_run_event WHERE message_id = :m AND seq > :s ORDER BY seq LIMIT 400", {"m": mid, "s": seq})
        for r in found:
            seq = r["seq"]
            yield sse({"type": r["kind"], "seq": seq, **(r["body"] or {})}, seq)
        if found:
            quiet = time.monotonic()
            continue
        row = _one("SELECT * FROM assistant_message WHERE id = :m", {"m": mid})
        if row is None:
            yield sse({"type": "error", "message": "That answer no longer exists."})
            return
        if row["status"] != "running":
            yield sse(final_event(row))
            return
        if settle_dead(mid):
            continue
        if time.monotonic() - quiet > 10:
            quiet = time.monotonic()
            yield ": keep-alive\n\n"
        time.sleep(0.4)
