"""FastAPI entry point: the application, its security middleware and its error handling.

Defence in depth, in the order a request meets it:
  1. request id + a hard limit on body size (uploads are also limited while streaming);
  2. rate limiting per client address (tighter on the login route);
  3. CORS restricted to the configured origins, credentials only for those;
  4. security headers on every response (CSP, no sniffing, no framing, no referrer, HSTS in production);
  5. authentication, CSRF, role and per-case access in the route dependencies (app/api/deps.py);
  6. constraints, triggers and views in the database, which hold whatever the code does.
Errors: a refused rule answers with the reason and the rule's name; an unexpected error answers with a
request id only. No stack trace, SQL text or file path ever reaches the client.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.api import routes_admin, routes_assistant, routes_auth, routes_cases, routes_evidence, routes_review
from app.api.deps import client_ip
from app.config import get_settings
from app.core.security import AuthError
from app.core.storage import UploadRefused
from app.db.session import get_engine, scalar
from app.logging_setup import configure_logging
from app.services.books import Refused

log = logging.getLogger("alip.api")
API = "/api/v1"


class RateLimiter:
    """Sliding one-minute window per key, in this process. nginx applies a second limit in front
    (deploy/nginx.conf), which is the one that holds across several API processes."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, per_minute: int) -> bool:
        now = time.monotonic()
        hits = self._hits[key]
        while hits and now - hits[0] > 60:
            hits.popleft()
        if len(hits) >= per_minute:
            return False
        hits.append(now)
        if len(self._hits) > 20000:                               # bound the memory an attacker can make us use
            for k in [k for k, v in self._hits.items() if not v or now - v[-1] > 60][:10000]:
                self._hits.pop(k, None)
        return True


def _signed_in(request: Request) -> bool:
    from app.core import security

    with get_engine().begin() as conn:
        return security.session_user(conn, request.cookies.get(security.SESSION_COOKIE)) is not None


def create_app() -> FastAPI:
    s = get_settings()
    if s.env != "test":                                         # under pytest the test runner owns the log streams
        configure_logging()
    docs = s.env != "prod"
    app = FastAPI(title="ALIP v3", version="0.1.0", docs_url=f"{API}/docs" if docs else None,
                  openapi_url=f"{API}/openapi.json" if docs else None, redoc_url=None)
    limiter = RateLimiter()
    app.state.limiter = limiter

    app.add_middleware(CORSMiddleware, allow_origins=s.allowed_origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["content-type", "x-csrf-token"],
                       max_age=600)

    @app.middleware("http")
    async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        request.state.request_id = uuid.uuid4().hex[:16]
        started = time.monotonic()
        ip = client_ip(request) or "unknown"
        path = request.url.path
        response: Response
        length = request.headers.get("content-length")
        if length and not length.isdigit():
            length = None
        is_upload = request.method == "POST" and path.rstrip("/").endswith(("/books", "/books/supplementary"))
        if length and not is_upload and int(length) > 256 * 1024:
            response = JSONResponse({"detail": "The request is too large."}, status_code=413, headers={"Connection": "close"})
        elif length and int(length) > (s.max_upload_mb + 5) * 1024 * 1024:
            response = JSONResponse({"detail": f"The request is larger than the limit of {s.max_upload_mb} MB."}, status_code=413)
        elif request.method == "POST" and "/books" in path and length and int(length) > 256 * 1024 and not _signed_in(request):
            # multipart bodies are parsed before the route's own checks run: refuse a large body from an unknown caller
            # BEFORE reading it, and close the connection so the rest is never received (security review H1)
            response = JSONResponse({"detail": "Please sign in."}, status_code=401, headers={"Connection": "close"})
        elif path.endswith("/auth/login") and not limiter.allow(f"login:{ip}", s.rate_limit_login_per_minute):
            response = JSONResponse({"detail": "Too many sign-in attempts. Wait a minute."}, status_code=429, headers={"Retry-After": "60"})
        elif path.startswith(API) and not limiter.allow(f"api:{ip}", s.rate_limit_api_per_minute):
            response = JSONResponse({"detail": "Too many requests. Slow down."}, status_code=429, headers={"Retry-After": "30"})
        else:
            response = await call_next(request)
        h = response.headers
        h["X-Request-Id"] = request.state.request_id
        h["X-Content-Type-Options"] = "nosniff"
        h["X-Frame-Options"] = "DENY"
        h["Referrer-Policy"] = "no-referrer"
        h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
        h["Cross-Origin-Opener-Policy"] = "same-origin"
        h["Cross-Origin-Resource-Policy"] = "same-site"
        if not path.startswith(f"{API}/docs") and "Content-Security-Policy" not in h:   # the connector's sign-in page sets its own
            h["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        if path.startswith(API):
            h["Cache-Control"] = "no-store"                       # case papers must not sit in a browser or proxy cache
        if s.cookie_secure:
            h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        user = getattr(request.state, "user", None)
        log.info("request", extra={"request_id": request.state.request_id, "method": request.method, "path": path,
                                   "status": response.status_code, "ms": round((time.monotonic() - started) * 1000),
                                   "user": user.username if user else None, "ip": ip})
        return response

    @app.exception_handler(Refused)
    async def refused(_: Request, exc: Refused) -> JSONResponse:
        return JSONResponse({"detail": exc.reason, "rule": exc.rule}, status_code=exc.status)

    @app.exception_handler(UploadRefused)
    async def upload_refused(_: Request, exc: UploadRefused) -> JSONResponse:
        return JSONResponse({"detail": str(exc), "rule": "upload"}, status_code=422)

    @app.exception_handler(AuthError)
    async def auth_error(_: Request, exc: AuthError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=401)

    @app.exception_handler(IntegrityError)
    async def integrity(_: Request, exc: IntegrityError) -> JSONResponse:
        # a rule of the database refused the write: say which rule, in the database's own words (first line only)
        diag = getattr(exc.orig, "diag", None)
        return JSONResponse({"detail": str(exc.orig).split("\n")[0], "rule": getattr(diag, "constraint_name", None)}, status_code=409)

    @app.exception_handler(DBAPIError)
    async def db_error(request: Request, exc: DBAPIError) -> JSONResponse:
        diag = getattr(exc.orig, "diag", None)
        if getattr(diag, "sqlstate", "") in ("22021", "22P05", "22001"):   # a character the database cannot store (e.g. NUL)
            return JSONResponse({"detail": "The text contains a character that cannot be stored."}, status_code=422)
        if getattr(diag, "sqlstate", "") in ("23001", "23514"):   # restrict_violation / check_violation raised by our triggers
            return JSONResponse({"detail": str(exc.orig).split("\n")[0], "rule": "database_rule"}, status_code=409)
        log.error("database error", extra={"request_id": request.state.request_id}, exc_info=exc)
        return JSONResponse({"detail": "The server could not complete the request.", "request_id": request.state.request_id}, status_code=500)

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled error", extra={"request_id": getattr(request.state, "request_id", None)}, exc_info=exc)
        return JSONResponse({"detail": "The server could not complete the request.",
                             "request_id": getattr(request.state, "request_id", None)}, status_code=500)

    @app.get(f"{API}/health", tags=["health"])
    def health() -> dict[str, object]:
        """Liveness and database check. Says nothing about cases, users or versions of what is inside."""
        try:
            with get_engine().connect() as conn:
                # the required codes: M01-M32 with M29A/M29B, and M33 since D-28 = 34 (the whole table shrank from 54 to 42
                # when M33A-M33M were removed, D-29, which had left this check saying "degraded" since 2 December 2026)
                required = scalar(conn, "SELECT count(*) FROM segment_code WHERE family = 'M' AND is_required")
                ok = required == 34
            return {"status": "ok" if ok else "degraded", "database": "connected", "required_segment_codes": 34 if ok else "unexpected"}
        except Exception:
            log.exception("health check failed")
            return JSONResponse({"status": "down", "database": "unreachable"}, status_code=503)  # type: ignore[return-value]

    for module in (routes_auth, routes_admin, routes_cases, routes_review, routes_evidence, routes_assistant):
        app.include_router(module.router, prefix=API)
    # The /mcp connector and the sign-in of assistants (D-38): outside /api/v1, at the addresses MCP clients look for.
    from app.connector import oauth as connector_oauth
    from app.connector import server as connector

    app.include_router(connector.router())
    app.include_router(connector_oauth.router())
    return app


app = create_app()
