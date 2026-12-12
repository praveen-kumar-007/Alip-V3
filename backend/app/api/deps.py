"""Request dependencies: the transaction, the logged-in user, roles, and per-case access.

Access model
  * No route except /health and /auth/login works without a valid session cookie.
  * Every state-changing request must carry the session's CSRF token in X-CSRF-Token.
  * Roles: reader < reviewer < administrator. A reader can only read. Writes need reviewer.
  * A user sees only the cases they are a member of; administrators see all. A case, book, page, span,
    issue or tally line of another case answers 404, exactly as if it did not exist, so ids cannot be probed.
  * One request = one database transaction: a change and its audit row commit together or not at all.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

from fastapi import Depends, HTTPException, Request
from sqlalchemy import Connection, text

from app.core import security
from app.core.security import User
from app.db.session import get_engine, one

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
NOT_FOUND = HTTPException(status_code=404, detail="Not found.")


def db() -> Iterator[Connection]:
    with get_engine().begin() as conn:
        yield conn


def current_user(request: Request, conn: Connection = Depends(db)) -> User:
    found = security.session_user(conn, request.cookies.get(security.SESSION_COOKIE))
    if found is None:
        raise HTTPException(status_code=401, detail="Please sign in.")
    user, csrf = found
    if request.method not in SAFE_METHODS and not security.csrf_ok(csrf, request.headers.get(security.CSRF_HEADER)):
        raise HTTPException(status_code=403, detail="Security token missing or wrong. Reload the page and try again.")
    conn.execute(text("SELECT set_config('alip.actor', :a, true)"), {"a": user.username})
    request.state.user = user
    return user


def require_role(minimum: str) -> Callable[..., User]:
    def check(request: Request, user: User = Depends(current_user)) -> User:
        if not user.has_role(minimum):
            raise HTTPException(status_code=403, detail=f"This action needs the {minimum} role.")
        if user.must_change_password and not request.url.path.endswith("/auth/change-password"):
            raise HTTPException(status_code=403, detail="Change your password before doing anything else.")
        return user
    return check


reader = require_role("reader")
reviewer = require_role("reviewer")
administrator = require_role("administrator")


def can_open_case(conn: Connection, user: User, case_id: int) -> bool:
    if user.role == "administrator":
        return one(conn, "SELECT 1 AS x FROM court_case WHERE id = :c", {"c": case_id}) is not None
    return one(conn, "SELECT 1 AS x FROM case_member WHERE case_id = :c AND user_id = :u", {"c": case_id, "u": user.id}) is not None


def open_case(conn: Connection, user: User, case_id: int) -> int:
    if not can_open_case(conn, user, case_id):
        raise NOT_FOUND
    return case_id


# How to find the case of a row, per kind of id that appears in a URL. Static SQL; the id is always bound.
_CASE_OF = {
    "book": "SELECT case_id FROM book WHERE id = :id",
    "page": "SELECT b.case_id FROM page p JOIN book b ON b.id = p.book_id WHERE p.id = :id",
    "span": "SELECT b.case_id FROM segment_span s JOIN book b ON b.id = s.book_id WHERE s.id = :id",
    "extent": "SELECT b.case_id FROM charge_sheet_extent e JOIN book b ON b.id = e.book_id WHERE e.id = :id",
    "report": "SELECT f.case_id FROM charge_sheet cs JOIN fir f ON f.id = cs.fir_id WHERE cs.id = :id",
    "issue": "SELECT case_id FROM issue WHERE id = :id",
    "disagreement": "SELECT b.case_id FROM ocr_disagreement d JOIN page p ON p.id = d.page_id JOIN book b ON b.id = p.book_id WHERE d.id = :id",
    "tally": "SELECT sz.case_id FROM tally t JOIN seized_item si ON si.id = t.seized_item_id JOIN seizure sz ON sz.id = si.seizure_id WHERE t.id = :id",
    "job": "SELECT case_id FROM job WHERE id = :id",
}


def case_of(conn: Connection, user: User, kind: str, entity_id: int) -> int:
    """The case a row belongs to, after checking the user may open it. 404 if the row is missing OR not theirs."""
    row = one(conn, _CASE_OF[kind], {"id": entity_id})
    if row is None or row["case_id"] is None:
        raise NOT_FOUND
    return open_case(conn, user, row["case_id"])


def client_ip(request: Request) -> str | None:
    """The caller's address. X-Forwarded-For is believed only for the number of proxies we run ourselves."""
    from app.config import get_settings

    hops = get_settings().trusted_proxy_count
    forwarded = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if hops > 0 and len(forwarded) >= hops:
        return forwarded[-hops]
    return request.client.host if request.client else None


def audit_ctx(request: Request) -> dict[str, Any]:
    return {"ip": client_ip(request), "request_id": getattr(request.state, "request_id", None)}
