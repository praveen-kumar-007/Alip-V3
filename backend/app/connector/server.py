"""/mcp: the Model Context Protocol over Streamable HTTP (JSON-RPC 2.0), for ALIP v3's record only.

    POST /mcp     one JSON-RPC 2.0 message or a batch -> application/json (202 for notifications). Needs a bearer token.
    GET  /mcp     in a browser: how to connect; with Accept: application/json, the list of tools
    OPTIONS /mcp  for assistants that run in a browser

Methods: initialize, ping, tools/list, tools/call, prompts/list, prompts/get, resources/list (empty), notifications/*.
The server keeps no session: every request stands alone. A tool that fails answers with isError and a sentence the
assistant can act on; the fault itself goes to the server's log.
"""

from __future__ import annotations

import html
import json
import logging
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from app.core.security import User

from . import oauth, prompts, tools
from .cite import base_url

log = logging.getLogger("alip.connector")
SERVER_INFO = {"name": "alip-v3", "title": "ALIP v3 case record", "version": "3.0.0"}
PROTOCOL_VERSIONS = ["2025-06-18", "2025-11-25", "2025-03-26", "2024-11-05"]
_CORS = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
         "Access-Control-Allow-Headers": "Content-Type, Accept, Authorization, Mcp-Session-Id, MCP-Protocol-Version, Last-Event-ID",
         "Access-Control-Expose-Headers": "WWW-Authenticate, Mcp-Session-Id", "Access-Control-Max-Age": "86400"}
GUIDE_CSP = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"


def public_tools() -> list[dict[str, Any]]:
    return [{k: v for k, v in t.items() if not k.startswith("_")} for t in tools.TOOLS]


def tool_result(name: str, arguments: dict[str, Any] | None, user: User) -> dict[str, Any]:
    try:
        out = tools.call(name, arguments, user)
    except tools.ToolError as e:
        return {"content": [{"type": "text", "text": str(e)}], "isError": True}
    except Exception as e:
        log.exception("connector tool %s failed", name)
        return {"content": [{"type": "text", "text": f"{name} could not be completed on the server ({type(e).__name__}). "
                                                     "Tell the user it failed; do not answer from memory in its place."}], "isError": True}
    content: list[dict[str, Any]] = [{"type": "text", "text": out["text"]}]
    for img in out.get("images") or []:
        content.append({"type": "image", "data": img["data"], "mimeType": img.get("mimeType", "image/png")})
    return {"content": content, "isError": False}


def handle(msg: Any, user: User) -> dict[str, Any] | None:
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None,
                "error": {"code": -32600, "message": "Not a JSON-RPC 2.0 request"}}
    mid, method, params = msg.get("id"), msg["method"], msg.get("params") or {}

    def ok(result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def err(code: int, words: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": words}}

    if mid is None:
        return None
    if method == "initialize":
        wanted = params.get("protocolVersion")
        return ok({"protocolVersion": wanted if wanted in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                   "capabilities": {"tools": {"listChanged": False}, "prompts": {"listChanged": False}},
                   "serverInfo": SERVER_INFO, "instructions": prompts.INSTRUCTIONS})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": public_tools()})
    if method == "tools/call":
        name = params.get("name")
        if name not in tools.HANDLERS:
            return err(-32602, f"Unknown tool: {name}")
        args = params.get("arguments")
        if args is not None and not isinstance(args, dict):
            return err(-32602, "arguments must be an object")
        return ok(tool_result(name, args, user))
    if method == "prompts/list":
        return ok({"prompts": prompts.listing()})
    if method == "prompts/get":
        try:
            return ok(prompts.render(params.get("name"), params.get("arguments")))
        except KeyError:
            return err(-32602, f"Unknown prompt: {params.get('name')}")
        except ValueError as e:
            return err(-32602, str(e))
    if method == "resources/list":
        return ok({"resources": []})
    if method == "resources/templates/list":
        return ok({"resourceTemplates": []})
    return err(-32601, f"Method not found: {method}")


def handle_body(body: Any, base: str, user: User) -> Any:
    mark = base_url.set(base)
    try:
        if isinstance(body, list):
            return [a for a in (handle(m, user) for m in body[:50]) if a is not None]
        return handle(body, user)
    finally:
        base_url.reset(mark)


def guide(base: str) -> str:
    rows = "".join(f"<tr><td>{html.escape(t['_group'])}</td><td><code>{html.escape(t['name'])}</code></td><td>{html.escape(t['description'])}</td></tr>"
                   for t in tools.TOOLS)
    addr = html.escape(f"{base}/mcp")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>ALIP v3 connector</title>
<style>body{{font-family:system-ui,Segoe UI,sans-serif;max-width:980px;margin:32px auto;padding:0 20px;color:#14213d;line-height:1.55}}
code,pre{{background:#f1f3f9;border-radius:6px;padding:2px 6px}}pre{{padding:12px;overflow:auto}}table{{border-collapse:collapse;width:100%;font-size:14px}}
td{{border-top:1px solid #e1e5ef;padding:7px 8px;vertical-align:top}}h2{{margin-top:28px}}</style></head><body>
<h1>ALIP v3 connector (MCP)</h1>
<p>This address lets an AI assistant read the case record of <b>ALIP v3</b> (v3's cases only), as the user who signs in, with proof for every fact. It can only read; it cannot change anything.</p>
<h2>Connect</h2>
<p><b>Claude (claude.ai or Claude Desktop):</b> Settings &rarr; Connectors &rarr; Add custom connector &rarr; URL <code>{addr}</code>. Claude opens ALIP v3's sign-in page; sign in with your ALIP v3 name and password.</p>
<p><b>Claude Code:</b></p><pre>claude mcp add --transport http alip-v3 {addr}</pre>
<p>then run <code>/mcp</code> in Claude Code and choose <i>Authenticate</i>. An administrator can instead make a token on the server
(<code>python -m app.cli mcp-token USER</code>) and add it with <code>--header "Authorization: Bearer TOKEN"</code>.</p>
<p>Note: Claude accepts only a server with a valid HTTPS certificate. A server with a self-signed certificate must first be given a host name and a real certificate.</p>
<h2>Tools</h2><table>{rows}</table></body></html>"""


def router() -> APIRouter:
    r = APIRouter(tags=["connector"])

    @r.options("/mcp", include_in_schema=False)
    def preflight() -> Response:
        return Response(status_code=204, headers=_CORS)

    @r.get("/mcp", summary="The connector: guide in a browser, list of tools as JSON")
    def about(request: Request) -> Response:
        accept = request.headers.get("accept", "")
        base = oauth.base_of(request)
        if "text/html" in accept:
            return HTMLResponse(guide(base), headers={"Cache-Control": "no-cache", "Content-Security-Policy": GUIDE_CSP})
        if "text/event-stream" in accept and "application/json" not in accept:
            return Response(status_code=405, headers={"Allow": "POST, OPTIONS", **_CORS})
        return JSONResponse({"server": SERVER_INFO, "address": f"{base}/mcp", "transport": "Streamable HTTP (JSON-RPC 2.0)",
                             "sign_in": "OAuth 2.1 with PKCE, or a bearer token made on the server",
                             "tools": [{"name": t["name"], "title": t["title"], "description": t["description"]} for t in tools.TOOLS],
                             "prompts": prompts.listing()}, headers=_CORS)

    @r.delete("/mcp", include_in_schema=False)
    def end_session() -> Response:
        return Response(status_code=405, headers={"Allow": "POST, OPTIONS", **_CORS})

    @r.post("/mcp", summary="The connector: Model Context Protocol (JSON-RPC 2.0)")
    async def rpc(request: Request) -> Response:
        base = oauth.base_of(request)
        user = await run_in_threadpool(oauth.caller, request.headers.get("authorization"))
        if user is None:
            return oauth.unauthorized(base)
        request.state.user = user
        raw = await request.body()
        if len(raw) > 1_000_000:
            return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "The request is too large."}},
                                status_code=413, headers=_CORS)
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error: the body is not JSON"}},
                                status_code=400, headers=_CORS)
        answer = await run_in_threadpool(handle_body, body, base, user)
        if answer is None or answer == []:
            return Response(status_code=202, headers=_CORS)
        return JSONResponse(answer, headers=_CORS)

    return r
