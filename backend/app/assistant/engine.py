"""The conversation loop of Ask ALIP (ported from ALIP v2, decision D-38): the model reads v3's record through the
connector's read-only tools (app/connector/tools.py) and answers with proof.

    run(...) yields events, in order:
        {"type": "status", "text": "Read pages: p. 1-40"}    a tool is being run
        {"type": "delta",  "text": "..."}                    answer text as it is written
        {"type": "reset"}                                    the text so far was a working note, not the answer
        {"type": "outcome", "outcome": Outcome}             the answer after the output guard

When a conversation is pinned to a case, the server writes that case into every tool call: the model cannot read
another case. Every tool answers as the signed-in user, from the cases that user may open.
"""

from __future__ import annotations

import contextvars
import logging
import threading
import time
from collections.abc import Generator, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from app.config import get_settings
from app.connector import tools as ctools
from app.connector.cite import base_url
from app.core.security import User

from . import guard, persona

log = logging.getLogger("alip.assistant")

_BY_NAME = {t["name"]: t for t in ctools.TOOLS}
ALLOWED_TOOLS = list(_BY_NAME)
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50), "claude-fable-5-2": (8.0, 40.0)}
MAX_IMAGES = 40
MAX_REPLY_TOKENS = 64_000
CONTEXT_FULL_AT = 850_000
TOOL_WORKERS = 4
# How deeply ALIP works on an answer: chosen on the Ask ALIP page and kept per user (assistant_pref). Same as v2.
DEPTHS: dict[str, dict[str, Any]] = {
    "no_limit": {"label": "No limit", "effort": "max", "steps": None, "continuations": None,
                 "about": "Reads everything that bears on the question, in full, with as many lookups as it takes. Slowest and most thorough."},
    "high": {"label": "High", "effort": "xhigh", "steps": 120, "continuations": 6,
             "about": "Reads every document the question turns on, in full, and cross-checks the lists against the pages."},
    "moderate": {"label": "Moderate", "effort": "medium", "steps": 40, "continuations": 2,
                 "about": "Reads the key pages and lists. A complete answer, without going through every file."},
    "low": {"label": "Low", "effort": "low", "steps": 12, "continuations": 0,
            "about": "A quick answer from the most relevant pages. Fastest."},
}
DEFAULT_DEPTH = "no_limit"
CONTINUE = ("Continue the answer exactly where it stopped, from the very next word. Do not repeat anything already written and do not "
            "summarise it; keep the same structure, numbering and citations until the answer is complete.")


def depth_of(name: str | None) -> tuple[str, dict[str, Any]]:
    key = name if name in DEPTHS else DEFAULT_DEPTH
    return key, DEPTHS[key]


class AssistantUnavailable(Exception):
    """Told to the user as it stands."""


_client_lock = threading.Lock()
_client_cache: dict[tuple[Any, ...], Any] = {}


def _client(anthropic: Any, api_key: str, timeout: float) -> Any:
    key = (api_key, timeout)
    with _client_lock:
        c = _client_cache.get(key)
        if c is None:
            _client_cache.clear()
            c = _client_cache[key] = anthropic.Anthropic(api_key=api_key, timeout=timeout, max_retries=2)
        return c


def available() -> tuple[bool, str]:
    s = get_settings()
    if not s.assistant_enabled:
        return False, "Ask ALIP is switched off on this server (ALIP_ASSISTANT_ENABLED)."
    if not s.anthropic_api_key:
        return False, "The AI service key is not set on this server (ALIP_ANTHROPIC_API_KEY)."
    return True, ""


def model_name() -> str:
    s = get_settings()
    return s.assistant_model or s.llm_model


def tool_defs() -> list[dict[str, Any]]:
    defs = [{"name": n, "description": _BY_NAME[n]["description"], "input_schema": _BY_NAME[n]["inputSchema"]} for n in ALLOWED_TOOLS]
    defs[-1] = {**defs[-1], "cache_control": {"type": "ephemeral"}}
    return defs


def _status(name: str, args: dict[str, Any]) -> str:
    title = _BY_NAME.get(name, {}).get("title", name)
    bits = []
    for k in ("query", "table", "name", "contains", "file", "code", "memo_no"):
        if args.get(k):
            bits.append(f"“{str(args[k])[:60]}”")
            break
    a = args.get("start_page") or args.get("page")
    if a:
        bits.append(f"p. {a}" + (f"-{args['end_page']}" if args.get("end_page") and args.get("end_page") != a else ""))
    return title + (": " + ", ".join(bits) if bits else "")


def cost_usd(model: str, usage: dict[str, int]) -> float:
    price = PRICES.get(model, (4.0, 20.0))
    return round((usage["input"] * price[0] + usage["cache_write"] * price[0] * 1.25 + usage["cache_read"] * price[0] * 0.1
                  + usage["output"] * price[1]) / 1e6, 4)


@dataclass
class Outcome:
    content: str = ""
    status: str = "ok"
    tools: list[dict[str, Any]] = field(default_factory=list)
    citations: dict[str, Any] = field(default_factory=dict)
    usage: dict[str, int] = field(default_factory=lambda: {"input": 0, "output": 0, "cache_write": 0, "cache_read": 0})
    cost: float = 0.0
    latency_ms: int = 0
    model: str = ""


def _pin(name: str, args: dict[str, Any], case: dict[str, Any] | None) -> dict[str, Any]:
    """The server, not the model, decides which case a tool reads."""
    args = dict(args or {})
    props = _BY_NAME[name]["inputSchema"].get("properties") or {}
    if case and "case" in props:
        args["case"] = case["id"]
    return args


def _run_tool(name: str, args: dict[str, Any], case: dict[str, Any] | None, user: User) -> tuple[str, dict[str, Any], list[dict[str, Any]], bool]:
    if name not in _BY_NAME:
        return f"There is no tool called {name}. Use only the tools listed.", {}, [], False
    if not isinstance(args, dict):
        return "The tool's arguments must be an object.", {}, [], False
    try:
        out = ctools.call(name, _pin(name, args, case), user)
    except ctools.ToolError as e:
        return str(e), {}, [], False
    except Exception as e:
        log.exception("assistant tool %s failed", name)
        return (f"{name} could not be completed on the server ({type(e).__name__}). Say that this part could not be read; "
                "do not answer it from memory."), {}, [], False
    return out["text"], out["data"], out["images"], True


def _start(pool: ThreadPoolExecutor, name: str, args: dict[str, Any], case: dict[str, Any] | None, user: User) -> Future[Any]:
    ctx = contextvars.copy_context()
    return pool.submit(ctx.run, _run_tool, name, args, case, user)


def _with_cache_mark(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = [dict(m) for m in messages]
    last = out[-1]
    content = last["content"]
    content = [{"type": "text", "text": content}] if isinstance(content, str) else [dict(b) if isinstance(b, dict) else b for b in content]
    if content and isinstance(content[-1], dict):
        content[-1] = {**content[-1], "cache_control": {"type": "ephemeral"}}
    last["content"] = content
    return out


def _stream(client: Any, kwargs: dict[str, Any], cancel: threading.Event, turn_text: list[str], early: dict[str, Future[Any]],
            pool: ThreadPoolExecutor, case: dict[str, Any] | None, user: User, last_round: bool) -> Generator[dict[str, Any], None, Any]:
    with client.messages.stream(**kwargs) as stream:
        for event in stream:
            if cancel.is_set():
                break
            if event.type == "content_block_delta" and getattr(event.delta, "type", "") == "text_delta":
                turn_text.append(event.delta.text)
                yield {"type": "delta", "text": event.delta.text}
            elif event.type == "content_block_stop" and not last_round:
                block: Any = getattr(event, "content_block", None)
                if getattr(block, "type", "") == "tool_use" and isinstance(block.input, dict) and block.id not in early:
                    early[block.id] = _start(pool, block.name, block.input, case, user)
        return stream.get_final_message()


def run(*, history: list[dict[str, Any]], question: str, case: dict[str, Any] | None, user: User, base: str,
        cancel: threading.Event, depth: str | None = None) -> Iterator[dict[str, Any]]:
    import anthropic

    s = get_settings()
    model = model_name()
    depth_key, spec = depth_of(depth)
    max_steps = min(spec["steps"] or s.assistant_max_steps, s.assistant_max_steps)
    max_continuations = s.assistant_max_continuations if spec["continuations"] is None else spec["continuations"]
    t0 = time.monotonic()
    res = Outcome(model=model)
    canary = guard.new_canary()
    system = [{"type": "text", "text": persona.STATIC, "cache_control": {"type": "ephemeral"}},
              {"type": "text", "text": persona.dynamic(canary=canary, user=user.full_name or user.username, case=case, depth=depth_key)}]
    messages: list[dict[str, Any]] = [*history, {"role": "user", "content": question}]
    client = _client(anthropic, s.anthropic_api_key, float(s.assistant_max_seconds))
    pool = ThreadPoolExecutor(max_workers=TOOL_WORKERS, thread_name_prefix="assistant-tool")
    datas_seen: list[Any] = []
    images_used = 0
    context = 0
    answer_parts: list[str] = []
    continuations = 0
    final_text = ""
    mark = base_url.set(base)
    try:
        for step in range(max_steps + 1):
            if cancel.is_set():
                res.status = "stopped"
                break
            last_round = step == max_steps or time.monotonic() - t0 > s.assistant_max_seconds * 0.9 or context > CONTEXT_FULL_AT
            send = list(messages)
            if last_round and step and not answer_parts:
                send.append({"role": "user", "content": (
                    "[ALIP server] Stop reading now and write the answer from everything read so far, in full. Then, under the heading "
                    "\"Still to be read\", list exactly which files and page ranges you have not yet read that bear on the question, and "
                    "end with one line telling the user to reply \"continue\". Do not call any more tools.")})
                if send[-2]["role"] == "user":            # two user turns in a row are merged into one
                    prev, note = send[-2]["content"], send[-1]["content"]
                    blocks = prev if isinstance(prev, list) else [{"type": "text", "text": prev}]
                    send = [*send[:-2], {"role": "user", "content": [*blocks, {"type": "text", "text": note}]}]
            turn_text: list[str] = []
            early: dict[str, Future[Any]] = {}
            kwargs = {"model": model, "max_tokens": MAX_REPLY_TOKENS, "system": system, "messages": _with_cache_mark(send),
                      "tools": tool_defs(), "output_config": {"effort": spec["effort"]}}
            try:
                response = yield from _stream(client, kwargs, cancel, turn_text, early, pool, case, user, last_round)
            except anthropic.AuthenticationError as e:
                raise AssistantUnavailable("The AI service key on the server is missing or not valid.") from e
            except anthropic.PermissionDeniedError as e:
                raise AssistantUnavailable("The AI service key on the server does not have access. Please tell the administrator.") from e
            except anthropic.RateLimitError as e:
                raise AssistantUnavailable("The AI service is busy for this account. Please try again in a minute.") from e
            except anthropic.BadRequestError as e:
                msg = str(getattr(e, "message", e))
                log.warning("assistant request refused: %s", msg[:500])
                if "credit" in msg.lower() or "billing" in msg.lower():
                    raise AssistantUnavailable("The AI service account has no credit left.") from e
                if "too long" in msg.lower() or "context" in msg.lower():
                    raise AssistantUnavailable("This conversation has grown too long to carry on. Start a new conversation and ask again.") from e
                raise AssistantUnavailable("ALIP could not process this request. Please try again, or ask in a new conversation.") from e
            except anthropic.APIStatusError as e:
                raise AssistantUnavailable(f"The AI service failed ({e.status_code}). Please try again.") from e
            except anthropic.APIConnectionError as e:
                raise AssistantUnavailable("The AI service could not be reached from the server. Please try again.") from e
            u = response.usage
            res.usage["input"] += u.input_tokens or 0
            res.usage["output"] += u.output_tokens or 0
            res.usage["cache_write"] += getattr(u, "cache_creation_input_tokens", 0) or 0
            res.usage["cache_read"] += getattr(u, "cache_read_input_tokens", 0) or 0
            context = ((u.input_tokens or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0)
                       + (getattr(u, "cache_read_input_tokens", 0) or 0) + (u.output_tokens or 0))
            if cancel.is_set():
                res.status = "stopped"
                final_text = "".join(answer_parts) + "".join(turn_text)
                break
            if response.stop_reason == "refusal":
                res.status = "blocked"
                final_text = "I can't help with that request. I can help you analyse the record, the law that applies, or draft an application."
                break
            tool_uses = [b for b in response.content if b.type == "tool_use"]
            text_now = "".join(b.text for b in response.content if b.type == "text") or "".join(turn_text)
            if response.stop_reason == "max_tokens" and not tool_uses:
                answer_parts.append(text_now)
                if continuations < max_continuations:
                    continuations += 1
                    messages.append({"role": "assistant", "content": response.content})
                    messages.append({"role": "user", "content": CONTINUE})
                    continue
                final_text = "".join(answer_parts) + "\n\n_[This answer continues: reply \"continue\" and ALIP will write the rest.]_"
                break
            if not tool_uses or last_round:
                final_text = "".join(answer_parts) + text_now
                break
            if answer_parts:
                answer_parts.append(text_now)
            elif turn_text:
                yield {"type": "reset"}
            messages.append({"role": "assistant", "content": response.content})
            started = {}
            for b in tool_uses:
                args = b.input if isinstance(b.input, dict) else {}
                yield {"type": "status", "text": _status(b.name, args)}
                started[b.id] = early.get(b.id) or _start(pool, b.name, args, case, user)
            results = []
            for b in tool_uses:
                args = b.input if isinstance(b.input, dict) else {}
                text, data, images, ok = started[b.id].result()
                res.tools.append({"name": b.name, "input": {k: v for k, v in args.items() if k != "case"}, "ok": ok})
                datas_seen.append(data)
                content: list[dict[str, Any]] = [{"type": "text", "text": guard.wrap_record(b.name, text)}]
                for img in images:
                    if images_used >= MAX_IMAGES:
                        content.append({"type": "text", "text": "(Further page images were not attached in this answer.)"})
                        break
                    images_used += 1
                    content.append({"type": "image", "source": {"type": "base64", "media_type": img.get("mimeType", "image/png"), "data": img["data"]}})
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": content, **({} if ok else {"is_error": True})})
            messages.append({"role": "user", "content": results})
        if not final_text.strip() and res.status == "ok":
            final_text = "I could not complete an answer to this. Please ask again, or narrow the question to one point."
            res.status = "error"
        checked, report = guard.check_output(final_text, canary=canary, secret_markers=persona.SECRET_MARKERS, datas=datas_seen, base=base)
        if report.get("withheld"):
            res.status = "blocked"
        res.content, res.citations = checked, report
    except AssistantUnavailable as e:
        res.status, res.content = "error", str(e)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
        base_url.reset(mark)
        res.cost = cost_usd(model, res.usage)
        res.latency_ms = int((time.monotonic() - t0) * 1000)
    yield {"type": "outcome", "outcome": res}


def history_from(rows_: list[dict[str, Any]], keep_chars: int = 1_500_000) -> list[dict[str, Any]]:
    """Earlier turns as plain text, newest kept when long. Pairs only, so the roles alternate."""
    turns: list[dict[str, Any]] = []
    pending = None
    for r in rows_:
        if r["role"] == "user":
            pending = r
        elif r["role"] == "assistant" and pending is not None:
            if r.get("status") in ("ok", "stopped") and (r["content"] or "").strip():
                turns += [{"role": "user", "content": pending["content"]}, {"role": "assistant", "content": r["content"]}]
            pending = None
    total = 0
    kept: list[dict[str, Any]] = []
    for i in range(len(turns) - 2, -1, -2):
        size = len(turns[i]["content"]) + len(turns[i + 1]["content"])
        if total + size > keep_chars:
            break
        kept = turns[i:i + 2] + kept
        total += size
    return kept
