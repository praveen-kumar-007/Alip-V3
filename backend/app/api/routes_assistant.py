"""Ask ALIP's routes (decision D-38, ported from ALIP v2). Everything reads v3's record only.

    GET    /assistant/status                    is it switched on; the model is never named to the page
    GET    /assistant/cases                     the cases a conversation can be pinned to (the user's own)
    GET    /assistant/preferences               the user's depth of answers and the choices
    PUT    /assistant/preferences               save the depth
    GET    /assistant/conversations             the user's conversations, newest first
    GET    /assistant/conversations/{id}        one conversation with its turns
    PATCH  /assistant/conversations/{id}        rename / pin to a case
    DELETE /assistant/conversations/{id}        remove it from the list (kept for the audit)
    POST   /assistant/chat                      ask: Server-Sent Events (start, status, delta, reset, final, error); the
                                                answer is a job of the server and runs to its end whatever the page does
    GET    /assistant/messages/{id}/stream      come back to a running answer (events after ?after=N)
    POST   /assistant/messages/{id}/stop        the Stop button

A user sees and continues only their own conversations. The history sent to the model is read from the database here,
never taken from the browser. The streaming routes check the session themselves and hold no database connection
while the answer streams.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app.api.deps import NOT_FOUND, SAFE_METHODS, can_open_case, db, reader
from app.assistant import engine, guard, runs
from app.connector import oauth
from app.connector.tools import cases_of
from app.core import security
from app.core.audit import audit
from app.core.security import User
from app.db.session import execute, get_engine, one, rows

log = logging.getLogger("alip.assistant")
router = APIRouter(prefix="/assistant", tags=["assistant"])
MAX_QUESTION = 20_000
STREAM_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}      # nginx must not hold the events back


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION)
    conversation_id: int | None = None
    case_id: int | None = None


class ConversationPatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    case_id: int | None = None


class PrefIn(BaseModel):
    depth: str = Field(pattern="^(no_limit|high|moderate|low)$")


def _stream_user(request: Request) -> User:
    """current_user without a dependency: no database connection stays open while the answer streams."""
    with get_engine().begin() as conn:
        found = security.session_user(conn, request.cookies.get(security.SESSION_COOKIE))
    if found is None:
        raise HTTPException(status_code=401, detail="Please sign in.")
    user, csrf = found
    if request.method not in SAFE_METHODS and not security.csrf_ok(csrf, request.headers.get(security.CSRF_HEADER)):
        raise HTTPException(status_code=403, detail="Security token missing or wrong. Reload the page and try again.")
    if user.must_change_password:
        raise HTTPException(status_code=403, detail="Change your password before doing anything else.")
    request.state.user = user
    return user


def _conversation(conn: Connection, user: User, cid: int) -> dict[str, Any]:
    conv = one(conn, "SELECT * FROM assistant_conversation WHERE id = :c AND user_id = :u AND NOT archived", {"c": cid, "u": user.id})
    if conv is None:
        raise NOT_FOUND
    return conv


def _case(conn: Connection, user: User, case_id: int | None) -> dict[str, Any] | None:
    if not case_id:
        return None
    if not can_open_case(conn, user, case_id):
        raise NOT_FOUND
    return one(conn, "SELECT id, label FROM court_case WHERE id = :c", {"c": case_id})


@router.get("/status")
def status(user: User = Depends(reader)) -> dict[str, Any]:
    ok, why = engine.available()
    return {"enabled": ok, "reason": why or None, "name": "ALIP Assistant", "depths": {k: {"label": v["label"], "about": v["about"]}
                                                                                        for k, v in engine.DEPTHS.items()}}


@router.get("/cases")
def cases(user: User = Depends(reader), conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    return [{"id": c["id"], "label": c["label"]} for c in cases_of(conn, user)]


@router.get("/preferences")
def get_pref(user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    row = one(conn, "SELECT depth FROM assistant_pref WHERE user_id = :u", {"u": user.id})
    return {"depth": row["depth"] if row else engine.DEFAULT_DEPTH,
            "choices": [{"key": k, "label": v["label"], "about": v["about"]} for k, v in engine.DEPTHS.items()]}


@router.put("/preferences")
def put_pref(body: PrefIn, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    execute(conn, """INSERT INTO assistant_pref (user_id, depth) VALUES (:u, :d)
                     ON CONFLICT (user_id) DO UPDATE SET depth = EXCLUDED.depth, updated_at = now()""", {"u": user.id, "d": body.depth})
    return {"depth": body.depth}


@router.get("/conversations")
def conversations(user: User = Depends(reader), conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    return rows(conn, """SELECT c.id, c.title, c.case_id, k.label AS case_label, c.updated_at FROM assistant_conversation c
                         LEFT JOIN court_case k ON k.id = c.case_id WHERE c.user_id = :u AND NOT c.archived
                         ORDER BY c.updated_at DESC LIMIT 200""", {"u": user.id})


@router.get("/conversations/{cid}")
def conversation(cid: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    conv = _conversation(conn, user, cid)
    if conv["case_id"] and not can_open_case(conn, user, conv["case_id"]):
        conv["case_id"] = None
    msgs = rows(conn, """SELECT id, role, content, status, depth, citations, latency_ms, created_at,
                                coalesce(jsonb_array_length(tools), 0) AS tools
                         FROM assistant_message WHERE conversation_id = :c ORDER BY id""", {"c": cid})
    case = one(conn, "SELECT label FROM court_case WHERE id = :c", {"c": conv["case_id"]}) if conv["case_id"] else None
    return {**conv, "case_label": case["label"] if case else None, "messages": msgs}


@router.patch("/conversations/{cid}")
def patch_conversation(cid: int, body: ConversationPatch, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    _conversation(conn, user, cid)
    if body.title is not None:
        execute(conn, "UPDATE assistant_conversation SET title = :t WHERE id = :c", {"t": body.title.strip()[:200] or "Conversation", "c": cid})
    if body.case_id is not None:
        case = _case(conn, user, body.case_id) if body.case_id else None
        execute(conn, "UPDATE assistant_conversation SET case_id = :k WHERE id = :c", {"k": case["id"] if case else None, "c": cid})
    return conversation(cid, user=user, conn=conn)


@router.delete("/conversations/{cid}")
def delete_conversation(cid: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    _conversation(conn, user, cid)
    execute(conn, "UPDATE assistant_conversation SET archived = true WHERE id = :c", {"c": cid})
    return {"archived": cid}


def _answer_job(mid: int, conv_id: int, question: str, case: dict[str, Any] | None, user: User, base: str, depth: str,
                history: list[dict[str, Any]], cancel: threading.Event) -> None:
    run = runs.Run(mid, cancel)
    outcome = None
    try:
        for ev in engine.run(history=history, question=question, case=case, user=user, base=base, cancel=cancel, depth=depth):
            if ev["type"] == "outcome":
                outcome = ev["outcome"]
            else:
                run.emit(ev)
    except Exception:
        log.exception("assistant answer %s failed", mid)
    finally:
        run.finish()
        with get_engine().begin() as conn:
            if outcome is None:
                execute(conn, "UPDATE assistant_message SET status = 'error', content = :c WHERE id = :m",
                        {"c": "The answer could not be completed on the server. Please ask again.", "m": mid})
            else:
                execute(conn, """UPDATE assistant_message SET content = :c, status = :s, model = :mo, tools = CAST(:t AS jsonb),
                                        citations = CAST(:ci AS jsonb), usage = CAST(:u AS jsonb), cost_usd = :cost, latency_ms = :l WHERE id = :m""",
                        {"c": outcome.content, "s": outcome.status, "mo": outcome.model, "t": json.dumps(outcome.tools, default=str),
                         "ci": json.dumps(outcome.citations, default=str), "u": json.dumps(outcome.usage), "cost": outcome.cost,
                         "l": outcome.latency_ms, "m": mid})
                audit(conn, actor=user.username, actor_role=user.role, action="assistant.answer", entity="assistant_message", entity_id=mid,
                      case_id=case["id"] if case else None, after={"status": outcome.status, "tools": len(outcome.tools), "cost_usd": outcome.cost})
            execute(conn, "UPDATE assistant_conversation SET updated_at = now() WHERE id = :c", {"c": conv_id})


@router.post("/chat")
def chat(body: AskIn, request: Request) -> StreamingResponse:
    user = _stream_user(request)
    ok, why = engine.available()
    if not ok:
        raise HTTPException(status_code=503, detail=why)
    question = guard.clean_input(body.question, MAX_QUESTION)
    if not question:
        raise HTTPException(status_code=422, detail="Ask a question.")
    with get_engine().begin() as conn:
        conn.execute(text("SELECT set_config('alip.actor', :a, true)"), {"a": user.username})
        if body.conversation_id:
            conv = _conversation(conn, user, body.conversation_id)
            if one(conn, "SELECT 1 AS x FROM assistant_message WHERE conversation_id = :c AND status = 'running'", {"c": conv["id"]}):
                raise HTTPException(status_code=409, detail="An answer is still being written in this conversation. Wait for it or press Stop.")
            if body.case_id is not None and body.case_id != conv["case_id"]:
                execute(conn, "UPDATE assistant_conversation SET case_id = :k WHERE id = :c",
                        {"k": (_case(conn, user, body.case_id) or {}).get("id"), "c": conv["id"]})
                conv["case_id"] = body.case_id or None
        else:
            case0 = _case(conn, user, body.case_id)
            made = one(conn, """INSERT INTO assistant_conversation (user_id, case_id, title) VALUES (:u, :k, :t) RETURNING *""",
                       {"u": user.id, "k": case0["id"] if case0 else None, "t": question.splitlines()[0][:80]})
            assert made is not None
            conv = made
        case = _case(conn, user, conv["case_id"])
        earlier = rows(conn, "SELECT role, content, status FROM assistant_message WHERE conversation_id = :c ORDER BY id", {"c": conv["id"]})
        pref = one(conn, "SELECT depth FROM assistant_pref WHERE user_id = :u", {"u": user.id})
        depth = pref["depth"] if pref else engine.DEFAULT_DEPTH
        execute(conn, "INSERT INTO assistant_message (conversation_id, role, content) VALUES (:c, 'user', :q)", {"c": conv["id"], "q": question})
        msg = one(conn, """INSERT INTO assistant_message (conversation_id, role, status, depth, heartbeat_at)
                           VALUES (:c, 'assistant', 'running', :d, now()) RETURNING id""", {"c": conv["id"], "d": depth})
        assert msg is not None
        execute(conn, "UPDATE assistant_conversation SET updated_at = now() WHERE id = :c", {"c": conv["id"]})
    mid = int(msg["id"])
    history = engine.history_from(earlier)
    threading.Thread(target=_answer_job, name=f"assistant-{mid}", daemon=True,
                     args=(mid, conv["id"], question, case, user, oauth.base_of(request), depth, history, threading.Event())).start()

    def events() -> Iterator[str]:
        yield runs.sse({"type": "start", "conversation_id": conv["id"], "message_id": mid, "case_id": conv["case_id"], "depth": depth})
        yield from runs.follow(mid, 0)

    return StreamingResponse(events(), media_type="text/event-stream", headers=STREAM_HEADERS)


@router.get("/messages/{mid}/stream")
def stream(mid: int, request: Request, after: int = Query(0, ge=0)) -> StreamingResponse:
    user = _stream_user(request)
    with get_engine().begin() as conn:
        row = one(conn, """SELECT m.id FROM assistant_message m JOIN assistant_conversation c ON c.id = m.conversation_id
                           WHERE m.id = :m AND c.user_id = :u""", {"m": mid, "u": user.id})
    if row is None:
        raise NOT_FOUND
    return StreamingResponse(runs.follow(mid, after), media_type="text/event-stream", headers=STREAM_HEADERS)


@router.post("/messages/{mid}/stop")
def stop(mid: int, user: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    n = execute(conn, """UPDATE assistant_message m SET stop_requested = true FROM assistant_conversation c
                         WHERE m.id = :m AND c.id = m.conversation_id AND c.user_id = :u AND m.status = 'running'""", {"m": mid, "u": user.id})
    return {"stopping": bool(n)}
