"""Sign-in, sign-out, the current user, and changing one's own password."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from app.api.deps import audit_ctx, client_ip, current_user, db
from app.config import get_settings
from app.core import security
from app.core.audit import audit
from app.core.security import AuthError, User
from app.db.session import get_engine, one
from app.services.books import Refused

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class PasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


def _set_cookies(response: Response, token: str, csrf: str) -> None:
    s = get_settings()
    common: dict[str, Any] = {"secure": s.cookie_secure, "samesite": "strict", "path": "/", "max_age": s.session_hours * 3600}
    response.set_cookie(security.SESSION_COOKIE, token, httponly=True, **common)       # not readable by scripts
    response.set_cookie(security.CSRF_COOKIE, csrf, httponly=False, **common)          # the page repeats it in a header


def _public(user: User) -> dict[str, Any]:
    return {"id": user.id, "username": user.username, "full_name": user.full_name, "role": user.role,
            "must_change_password": user.must_change_password}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response) -> dict[str, Any]:
    ip = client_ip(request)
    with get_engine().connect() as conn:
        try:
            user, token, csrf = security.login(conn, body.username, body.password, ip, request.headers.get("user-agent"))
            audit(conn, actor=user.username, actor_role=user.role, action="auth.login", entity="app_user", entity_id=user.id, **audit_ctx(request))
            conn.commit()
        except AuthError:
            # A refused sign-in must still be COMMITTED: the failure counter (and the lock it may set) and the
            # audit row are written in this same transaction, so a wrong password can never be retried for free.
            # the name typed by an anonymous caller is DATA (entity_id), never the actor of an audit row
            audit(conn, actor="anonymous", action="auth.login_failed", entity="app_user",
                  entity_id="".join(ch for ch in body.username.strip().lower()[:80] if ch.isprintable()) or "?", **audit_ctx(request))
            conn.commit()
            raise
    _set_cookies(response, token, csrf)
    return {"user": _public(user), "csrf_token": csrf}


@router.post("/logout")
def logout(request: Request, response: Response, user: User = Depends(current_user), conn: Connection = Depends(db)) -> dict[str, str]:
    security.logout(conn, request.cookies.get(security.SESSION_COOKIE))
    audit(conn, actor=user.username, actor_role=user.role, action="auth.logout", entity="app_user", entity_id=user.id, **audit_ctx(request))
    response.delete_cookie(security.SESSION_COOKIE, path="/")
    response.delete_cookie(security.CSRF_COOKIE, path="/")
    return {"status": "signed out"}


@router.get("/me")
def me(request: Request, user: User = Depends(current_user), conn: Connection = Depends(db)) -> dict[str, Any]:
    found = security.session_user(conn, request.cookies.get(security.SESSION_COOKIE))
    return {"user": _public(user), "csrf_token": found[1] if found else None}


@router.post("/change-password")
def change_password(body: PasswordIn, request: Request, response: Response, user: User = Depends(current_user),
                    conn: Connection = Depends(db)) -> dict[str, str]:
    row = one(conn, "SELECT password_hash FROM app_user WHERE id = :id", {"id": user.id})
    if row is None or not security._verify(row["password_hash"], body.current_password):
        raise Refused("The current password is wrong.", status=403)
    try:
        security.change_password(conn, user.id, body.new_password, user.username)       # also signs out every session
    except ValueError as exc:
        raise Refused(str(exc), status=422) from exc
    audit(conn, actor=user.username, actor_role=user.role, action="auth.change_password", entity="app_user", entity_id=user.id, **audit_ctx(request))
    response.delete_cookie(security.SESSION_COOKIE, path="/")
    response.delete_cookie(security.CSRF_COOKIE, path="/")
    return {"status": "password changed; sign in again"}
