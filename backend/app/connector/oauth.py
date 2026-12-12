"""Sign-in of an assistant (Claude, ChatGPT ...) to /mcp: OAuth 2.1 with PKCE, with v3's own users and passwords.

v3 always has users, so /mcp always needs a sign-in. What a caller may present, as `Authorization: Bearer ...`:
    * an access token issued here after a user signed in with their v3 name and password (the flow below);
    * a token made by an administrator on the server: `python -m app.cli mcp-token <user name>` (for Claude Code, Claude
      Desktop or a script that cannot run the flow).

The flow an assistant runs by itself:
    POST /mcp without a token                       -> 401, naming the description below
    GET  /.well-known/oauth-protected-resource      which server issues tokens for /mcp
    GET  /.well-known/oauth-authorization-server    where to register, authorise and get tokens
    POST /oauth/register                            the assistant registers itself (a public client, no secret)
    GET  /oauth/authorize                           the user sees v3's sign-in page and signs in
    POST /oauth/token                               the code is exchanged for tokens (PKCE S256 is mandatory)

Only SHA-256 hashes of codes and tokens are stored. A token gives the right to READ through the connector's tools,
as the user who allowed it, for that user's cases only; the rest of the API does not accept it.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import secrets
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app.api.deps import client_ip
from app.core import security
from app.core.audit import audit
from app.core.security import AuthError, User
from app.db.session import execute, get_engine, one

from .cite import public_url

CODE_MINUTES = 5
ACCESS_HOURS = 8
REFRESH_DAYS = 60
SCOPE = "alip.read"
# The sign-in page is a plain form: its own policy lets it post to this server, after which the browser follows the
# redirect to the assistant's registered address (https, or this computer for a desktop tool).
PAGE_CSP = ("default-src 'none'; style-src 'unsafe-inline'; form-action 'self' https: http://localhost:* http://127.0.0.1:*; "
            "frame-ancestors 'none'; base-uri 'none'")


def sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def pkce_ok(verifier: str | None, challenge: str | None) -> bool:
    """S256: the challenge is the URL-safe base64 of the SHA-256 of the verifier, without padding."""
    if not verifier or not challenge or not 43 <= len(verifier) <= 128:
        return False
    made = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii", "ignore")).digest()).rstrip(b"=").decode()
    return hmac.compare_digest(made, challenge)


def redirect_ok(uri: str | None) -> bool:
    """Where a code may be sent: an https address, or this computer (http://localhost, 127.0.0.1) for desktop tools."""
    try:
        u = urlparse(uri or "")
    except ValueError:
        return False
    if u.fragment or not u.netloc:
        return False
    return u.scheme == "https" or (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1"))


def resource_metadata(base: str) -> dict[str, Any]:
    return {"resource": f"{base}/mcp", "authorization_servers": [base], "bearer_methods_supported": ["header"],
            "scopes_supported": [SCOPE], "resource_name": "ALIP v3 case record"}


def server_metadata(base: str) -> dict[str, Any]:
    return {"issuer": base, "authorization_endpoint": f"{base}/oauth/authorize", "token_endpoint": f"{base}/oauth/token",
            "registration_endpoint": f"{base}/oauth/register", "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"], "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"], "scopes_supported": [SCOPE]}


def base_of(request: Request) -> str:
    h = request.headers
    return public_url(h.get("x-forwarded-proto") or request.url.scheme, h.get("x-forwarded-host") or h.get("host"))


def caller(authorization: str | None) -> User | None:
    """The user behind a bearer token, or None."""
    token = (authorization or "").removeprefix("Bearer ").strip()
    if not token or len(token) > 200:
        return None
    with get_engine().begin() as conn:
        row = one(conn, """SELECT u.* FROM oauth_token t JOIN app_user u ON u.id = t.user_id
                           WHERE t.token_sha = :t AND t.kind = 'access' AND t.expires_at > now() AND u.is_active""", {"t": sha(token)})
    if row is None:
        return None
    return User(row["id"], row["username"], row["full_name"], row["role"], row["must_change_password"])


def unauthorized(base: str) -> Response:
    return JSONResponse({"error": "unauthorized", "error_description": "Sign in to ALIP v3 to use this connector."}, status_code=401,
                        headers={"WWW-Authenticate": f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource"',
                                 "Access-Control-Allow-Origin": "*", "Access-Control-Expose-Headers": "WWW-Authenticate"})


def make_token(username: str, days: int = 90) -> str:
    """A token for one user, made by an administrator on the server (python -m app.cli mcp-token NAME). Returns it once."""
    token = secrets.token_urlsafe(40)
    with get_engine().begin() as conn:
        user = one(conn, "SELECT id FROM app_user WHERE username = :u AND is_active", {"u": username.strip().lower()})
        if user is None:
            raise SystemExit(f"No active user called {username}.")
        execute(conn, """INSERT INTO oauth_client (client_id, client_name, redirect_uris) VALUES ('alip-cli', 'Token made on the server', '[]')
                         ON CONFLICT (client_id) DO NOTHING""")
        execute(conn, """INSERT INTO oauth_token (token_sha, kind, client_id, user_id, expires_at)
                         VALUES (:t, 'access', 'alip-cli', :u, now() + make_interval(days => :d))""", {"t": sha(token), "u": user["id"], "d": days})
        audit(conn, actor="system", action="connector.token_made", entity="app_user", entity_id=user["id"], after={"days": days})
    return token


# --------------------------------------------------------------------------- the sign-in page
def _page(params: dict[str, str], client_name: str, message: str = "") -> str:
    hidden = "".join(f'<input type="hidden" name="{html.escape(k)}" value="{html.escape(v)}">' for k, v in params.items())
    err = f'<div class="err">{html.escape(message)}</div>' if message else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sign in to ALIP v3</title>
<style>body{{font-family:system-ui,-apple-system,Segoe UI,sans-serif;background:#eef1f8;margin:0;display:grid;place-items:center;min-height:100vh;color:#14213d}}
form{{background:#fff;border:1px solid #d9deea;border-radius:14px;padding:28px 30px;width:min(400px,calc(100vw - 32px));box-shadow:0 10px 30px rgba(20,33,61,.12)}}
h1{{font-size:20px;margin:0 0 6px}}p{{font-size:13.5px;color:#55607a;margin:0 0 16px;line-height:1.5}}label{{display:block;font-size:12.5px;font-weight:600;margin:12px 0 4px}}
input[type=text],input[type=password]{{width:100%;box-sizing:border-box;padding:9px 11px;border:1px solid #c8cfdf;border-radius:8px;font:inherit}}
button{{margin-top:18px;width:100%;padding:10px;border:0;border-radius:8px;background:#1f3a8a;color:#fff;font:inherit;font-weight:600;cursor:pointer}}
.err{{background:#fdecea;color:#a12a1f;border-radius:8px;padding:8px 10px;font-size:13px;margin-bottom:8px}}small{{display:block;margin-top:14px;color:#7a849c;font-size:12px;line-height:1.45}}</style></head>
<body><form method="post" action="/oauth/authorize">
<h1>Sign in to ALIP v3</h1>
<p><b>{html.escape(client_name or 'An assistant')}</b> asks to read the case record of ALIP v3 through its connector. It will be able to read the cases you can open; it cannot change anything.</p>
{err}{hidden}
<label for="u">Your ALIP v3 user name</label><input id="u" type="text" name="username" autocomplete="username" required autofocus>
<label for="p">Password</label><input id="p" type="password" name="password" autocomplete="current-password" required>
<button type="submit">Sign in and allow</button>
<small>Use the same name and password as on the ALIP v3 screens. Close this window if you did not ask an assistant to connect.</small>
</form></body></html>"""


_AUTH_FIELDS = ("response_type", "client_id", "redirect_uri", "code_challenge", "code_challenge_method", "state", "scope", "resource")


def _check_request(p: dict[str, str]) -> tuple[dict[str, Any] | None, str | None]:
    with get_engine().begin() as conn:
        client = one(conn, "SELECT client_id, client_name, redirect_uris FROM oauth_client WHERE client_id = :c", {"c": p.get("client_id") or ""})
    if not client:
        return None, "This assistant is not registered with ALIP v3. Remove the connector in the assistant and add it again."
    if p.get("redirect_uri") not in (client["redirect_uris"] or []):
        return None, "The address this assistant wants the answer sent to is not the one it registered."
    if p.get("response_type") != "code" or p.get("code_challenge_method") != "S256" or not p.get("code_challenge"):
        return None, "This assistant did not ask in the way ALIP requires (authorization code with PKCE S256)."
    return client, None


def _html(body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(body, status_code=status, headers={"Cache-Control": "no-store", "Content-Security-Policy": PAGE_CSP})


def _token_pair(conn: Any, client_id: str, user_id: int) -> dict[str, Any]:
    access, refresh = secrets.token_urlsafe(40), secrets.token_urlsafe(40)
    execute(conn, "DELETE FROM oauth_token WHERE expires_at <= now()")
    execute(conn, """INSERT INTO oauth_token (token_sha, kind, client_id, user_id, expires_at)
                     VALUES (:a, 'access', :c, :u, now() + make_interval(hours => :h)), (:r, 'refresh', :c, :u, now() + make_interval(days => :d))""",
            {"a": sha(access), "r": sha(refresh), "c": client_id, "u": user_id, "h": ACCESS_HOURS, "d": REFRESH_DAYS})
    return {"access_token": access, "token_type": "Bearer", "expires_in": ACCESS_HOURS * 3600, "refresh_token": refresh, "scope": SCOPE}


def _oauth_error(code: str, words: str, status: int = 400) -> Response:
    return JSONResponse({"error": code, "error_description": words}, status_code=status, headers={"Cache-Control": "no-store"})


async def _form(request: Request) -> dict[str, str]:
    body = await request.body()
    if len(body) > 16_384:
        return {}
    return {k: v[0] for k, v in parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True).items()}


def router() -> APIRouter:
    r = APIRouter(tags=["connector sign-in"])
    cors = {"Access-Control-Allow-Origin": "*", "Cache-Control": "max-age=300"}

    @r.get("/.well-known/oauth-protected-resource", include_in_schema=False)
    @r.get("/.well-known/oauth-protected-resource/mcp", include_in_schema=False)
    def protected_resource(request: Request) -> Response:
        return JSONResponse(resource_metadata(base_of(request)), headers=cors)

    @r.get("/.well-known/oauth-authorization-server", include_in_schema=False)
    @r.get("/.well-known/oauth-authorization-server/mcp", include_in_schema=False)
    @r.get("/.well-known/openid-configuration", include_in_schema=False)
    def authorization_server(request: Request) -> Response:
        return JSONResponse(server_metadata(base_of(request)), headers=cors)

    @r.post("/oauth/register", include_in_schema=False)
    async def register(request: Request) -> Response:
        try:
            body = json.loads(await request.body())
        except (ValueError, UnicodeDecodeError):
            return _oauth_error("invalid_client_metadata", "The registration must be JSON.")
        uris = body.get("redirect_uris") if isinstance(body, dict) else None
        if not isinstance(uris, list) or not uris or len(uris) > 10 or not all(isinstance(u, str) and redirect_ok(u) for u in uris):
            return _oauth_error("invalid_redirect_uri", "redirect_uris must be https addresses (or http://localhost for a tool on this computer).")
        client_id = "alip-" + secrets.token_urlsafe(18)
        name = str(body.get("client_name") or "An assistant")[:120]
        with get_engine().begin() as conn:
            execute(conn, """DELETE FROM oauth_client c WHERE c.created_at < now() - interval '30 days' AND c.client_id <> 'alip-cli'
                               AND NOT EXISTS (SELECT 1 FROM oauth_token t WHERE t.client_id = c.client_id)""")
            execute(conn, "INSERT INTO oauth_client (client_id, client_name, redirect_uris) VALUES (:c, :n, CAST(:u AS jsonb))",
                    {"c": client_id, "n": name, "u": json.dumps(uris)})
        return JSONResponse({"client_id": client_id, "client_name": name, "redirect_uris": uris, "token_endpoint_auth_method": "none",
                             "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"], "scope": SCOPE},
                            status_code=201, headers={"Cache-Control": "no-store", "Access-Control-Allow-Origin": "*"})

    @r.get("/oauth/authorize", include_in_schema=False)
    def authorize(request: Request) -> Response:
        p = {k: request.query_params.get(k, "") for k in _AUTH_FIELDS}
        client, problem = _check_request(p)
        if problem or client is None:
            return _html(_page({}, "", problem or ""), 400)
        return _html(_page(p, client["client_name"]))

    @r.post("/oauth/authorize", include_in_schema=False)
    async def authorize_submit(request: Request) -> Response:
        form = await _form(request)
        p = {k: form.get(k, "") for k in _AUTH_FIELDS}
        client, problem = _check_request(p)
        if problem or client is None:
            return _html(_page({}, "", problem or ""), 400)
        ip = client_ip(request)
        with get_engine().connect() as conn:
            try:
                user, token, _csrf = security.login(conn, form.get("username", ""), form.get("password", ""), ip, request.headers.get("user-agent"))
                security.logout(conn, token)              # the sign-in only tells who allows the assistant; no screen session stays open
                audit(conn, actor=user.username, actor_role=user.role, action="connector.allowed", entity="oauth_client",
                      entity_id=client["client_id"], ip=ip)
                conn.commit()
            except AuthError as exc:
                audit(conn, actor="anonymous", action="auth.login_failed", entity="app_user",
                      entity_id="".join(ch for ch in form.get("username", "").strip().lower()[:80] if ch.isprintable()) or "?", ip=ip)
                conn.commit()
                return _html(_page(p, client["client_name"], str(exc)), 401)
        code = secrets.token_urlsafe(32)
        with get_engine().begin() as conn:
            execute(conn, "DELETE FROM oauth_code WHERE expires_at <= now()")
            execute(conn, """INSERT INTO oauth_code (code_sha, client_id, user_id, redirect_uri, code_challenge, expires_at)
                             VALUES (:s, :c, :u, :r, :ch, now() + make_interval(mins => :m))""",
                    {"s": sha(code), "c": client["client_id"], "u": user.id, "r": p["redirect_uri"], "ch": p["code_challenge"], "m": CODE_MINUTES})
        sep = "&" if urlparse(p["redirect_uri"]).query else "?"
        answer = {"code": code, **({"state": p["state"]} if p["state"] else {})}
        return RedirectResponse(p["redirect_uri"] + sep + urlencode(answer), status_code=302,
                                headers={"Cache-Control": "no-store", "Content-Security-Policy": PAGE_CSP})

    @r.post("/oauth/token", include_in_schema=False)
    async def token(request: Request) -> Response:
        form = await _form(request)
        grant = form.get("grant_type")
        with get_engine().begin() as conn:
            if grant == "authorization_code":
                row = one(conn, """DELETE FROM oauth_code WHERE code_sha = :s
                                   RETURNING client_id, user_id, redirect_uri, code_challenge, expires_at > now() AS live""", {"s": sha(form.get("code", ""))})
                if not row or not row["live"]:
                    return _oauth_error("invalid_grant", "The code is wrong, used or too old. Connect again.")
                if form.get("client_id") != row["client_id"] or form.get("redirect_uri") != row["redirect_uri"]:
                    return _oauth_error("invalid_grant", "The code was issued to another assistant or address.")
                if not pkce_ok(form.get("code_verifier"), row["code_challenge"]):
                    return _oauth_error("invalid_grant", "The code verifier does not match (PKCE).")
                out = _token_pair(conn, row["client_id"], row["user_id"])
            elif grant == "refresh_token":
                row = one(conn, """DELETE FROM oauth_token t USING app_user u
                                   WHERE t.token_sha = :s AND t.kind = 'refresh' AND u.id = t.user_id AND u.is_active
                                   RETURNING t.client_id, t.user_id, t.expires_at > now() AS live""", {"s": sha(form.get("refresh_token", ""))})
                if not row or not row["live"] or (form.get("client_id") and form["client_id"] != row["client_id"]):
                    return _oauth_error("invalid_grant", "Sign in again.")
                out = _token_pair(conn, row["client_id"], row["user_id"])
            else:
                return _oauth_error("unsupported_grant_type", "Use authorization_code or refresh_token.")
        return JSONResponse(out, headers={"Cache-Control": "no-store", "Pragma": "no-cache", "Access-Control-Allow-Origin": "*"})

    return r
