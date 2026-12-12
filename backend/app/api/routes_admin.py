"""Administrator routes: users, case membership, the audit log, law-table verification."""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import Connection
from sqlalchemy.exc import IntegrityError

from app.api.deps import administrator, audit_ctx, db, open_case, reader
from app.core import security
from app.core.audit import audit
from app.core.security import ROLES, User
from app.db.session import execute, one, rows, scalar
from app.services.books import Refused

router = APIRouter(tags=["admin"])


class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=40)
    full_name: str = Field(min_length=1, max_length=120)
    role: str
    password: str = Field(min_length=1, max_length=256)


class UserPatch(BaseModel):
    role: str | None = None
    is_active: bool | None = None
    new_password: str | None = Field(default=None, max_length=256)


class MemberIn(BaseModel):
    user_id: int


def _public(u: dict[str, Any]) -> dict[str, Any]:
    return {k: u[k] for k in ("id", "username", "full_name", "role", "is_active", "must_change_password", "locked_until", "created_at")}


@router.get("/admin/users")
def list_users(_: User = Depends(administrator), conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    return [_public(u) for u in rows(conn, "SELECT * FROM app_user ORDER BY username")]


@router.post("/admin/users", status_code=201)
def add_user(body: UserIn, request: Request, admin: User = Depends(administrator), conn: Connection = Depends(db)) -> dict[str, Any]:
    try:
        with conn.begin_nested():
            uid = security.create_user(conn, body.username, body.full_name, body.role, body.password, admin.username)
    except ValueError as exc:
        raise Refused(str(exc), status=422) from exc
    except IntegrityError as exc:
        raise Refused("That user name is already taken.", "app_user_username_key") from exc
    audit(conn, actor=admin.username, actor_role=admin.role, action="user.create", entity="app_user", entity_id=uid,
          after={"username": body.username.lower(), "role": body.role}, **audit_ctx(request))
    return _public(one(conn, "SELECT * FROM app_user WHERE id = :id", {"id": uid}))  # type: ignore[arg-type]


@router.patch("/admin/users/{user_id}")
def change_user(user_id: int, body: UserPatch, request: Request, admin: User = Depends(administrator),
                conn: Connection = Depends(db)) -> dict[str, Any]:
    before = one(conn, "SELECT * FROM app_user WHERE id = :id", {"id": user_id})
    if before is None:
        raise Refused("No such user.", status=404)
    if body.role is not None and body.role not in ROLES:
        raise Refused("Unknown role.", status=422)
    demoting = (body.role is not None and body.role != "administrator") or body.is_active is False
    if before["role"] == "administrator" and demoting and scalar(
            conn, "SELECT count(*) FROM app_user WHERE role = 'administrator' AND is_active AND id <> :id", {"id": user_id}) == 0:
        raise Refused("This is the last active administrator; the system would be left without one.", status=422)
    if body.role is not None:
        execute(conn, "UPDATE app_user SET role = :r WHERE id = :id", {"r": body.role, "id": user_id})
    if body.is_active is not None:
        execute(conn, "UPDATE app_user SET is_active = :a WHERE id = :id", {"a": body.is_active, "id": user_id})
    if body.new_password is not None:
        problems = security.password_problems(body.new_password, before["username"])
        if problems:
            raise Refused("password: " + "; ".join(problems), status=422)
        execute(conn, """UPDATE app_user SET password_hash = :h, must_change_password = true, failed_logins = 0, locked_until = NULL,
                         password_changed_at = now() WHERE id = :id""", {"h": security.hash_password(body.new_password), "id": user_id})
    if body.role is not None or body.is_active is False or body.new_password is not None:
        security.revoke_all_sessions(conn, user_id)              # a changed role or password takes effect at once
    after = one(conn, "SELECT * FROM app_user WHERE id = :id", {"id": user_id})
    assert after is not None
    audit(conn, actor=admin.username, actor_role=admin.role, action="user.change", entity="app_user", entity_id=user_id,
          before={"role": before["role"], "is_active": before["is_active"]},
          after={"role": after["role"], "is_active": after["is_active"], "password_reset": body.new_password is not None}, **audit_ctx(request))
    return _public(after)


@router.get("/cases/{case_id}/members")
def members(case_id: int, user: User = Depends(administrator), conn: Connection = Depends(db)) -> list[dict[str, Any]]:
    open_case(conn, user, case_id)
    return rows(conn, """SELECT u.id, u.username, u.full_name, u.role, m.added_by, m.added_at FROM case_member m
                         JOIN app_user u ON u.id = m.user_id WHERE m.case_id = :c ORDER BY u.username""", {"c": case_id})


@router.post("/cases/{case_id}/members", status_code=201)
def add_member(case_id: int, body: MemberIn, request: Request, admin: User = Depends(administrator), conn: Connection = Depends(db)) -> dict[str, str]:
    open_case(conn, admin, case_id)
    if not one(conn, "SELECT 1 AS x FROM app_user WHERE id = :u AND is_active", {"u": body.user_id}):
        raise Refused("No such active user.", status=404)
    execute(conn, "INSERT INTO case_member (case_id, user_id, added_by) VALUES (:c, :u, :by) ON CONFLICT DO NOTHING",
            {"c": case_id, "u": body.user_id, "by": admin.username})
    audit(conn, actor=admin.username, actor_role=admin.role, action="case.member_add", entity="case_member", entity_id=body.user_id,
          case_id=case_id, **audit_ctx(request))
    return {"status": "added"}


@router.delete("/cases/{case_id}/members/{user_id}")
def remove_member(case_id: int, user_id: int, request: Request, admin: User = Depends(administrator), conn: Connection = Depends(db)) -> dict[str, str]:
    open_case(conn, admin, case_id)
    execute(conn, "DELETE FROM case_member WHERE case_id = :c AND user_id = :u", {"c": case_id, "u": user_id})
    audit(conn, actor=admin.username, actor_role=admin.role, action="case.member_remove", entity="case_member", entity_id=user_id,
          case_id=case_id, **audit_ctx(request))
    return {"status": "removed"}


@router.get("/admin/audit")
def audit_log(case_id: int | None = None, actor: str | None = None, action: str | None = None, limit: int = Query(200, ge=1, le=1000),
              before_id: int | None = None, _: User = Depends(administrator), conn: Connection = Depends(db)) -> dict[str, Any]:
    """The audit log, newest first. Read-only: there is no route, and no database permission, to change it."""
    items = rows(conn, """
        SELECT id, at, actor, actor_role, action, entity, entity_id, case_id, before, after, ip, request_id FROM audit_log
        WHERE (CAST(:c AS int) IS NULL OR case_id = :c) AND (CAST(:a AS text) IS NULL OR actor = :a)
          AND (CAST(:ac AS text) IS NULL OR action LIKE :ac || '%') AND (CAST(:b AS bigint) IS NULL OR id < :b)
        ORDER BY id DESC LIMIT :lim""", {"c": case_id, "a": actor, "ac": action, "b": before_id, "lim": limit})
    return {"items": items, "next_before_id": items[-1]["id"] if len(items) == limit else None}


@router.get("/admin/audit/verify")
def audit_verify(_: User = Depends(administrator), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Recompute the hash chain. `broken` lists the ids whose stored hash does not match."""
    broken = [r["id"] for r in rows(conn, "SELECT id FROM check_audit_chain_broken ORDER BY id LIMIT 100")]
    return {"rows": scalar(conn, "SELECT count(*) FROM audit_log"), "intact": not broken, "broken": broken}


# --------------------------------------------------------------------------- law tables (Step 20)
@router.get("/law/sections", tags=["law"])
def law_sections(_: User = Depends(reader), conn: Connection = Depends(db)) -> dict[str, Any]:
    """Every mapping carries its `verified` flag. Unverified rows must be shown as [verify] wherever they appear."""
    return {"sections": rows(conn, "SELECT * FROM statute_section ORDER BY act, id"),
            "not_found": rows(conn, "SELECT * FROM statute_not_found ORDER BY act, section"),
            "note": "Numbers come from Appendix A of the architecture document, which marks them [verify]. "
                    "No judgment is cited anywhere in this system: [authority to be verified]."}


@router.post("/law/sections/{section_id}/verify", tags=["law"])
def law_verify(section_id: int, request: Request, admin: User = Depends(administrator), conn: Connection = Depends(db)) -> dict[str, Any]:
    """An administrator records that a lawyer has checked this row against the bare Act."""
    before = one(conn, "SELECT * FROM statute_section WHERE id = :id", {"id": section_id})
    if before is None:
        raise Refused("No such section.", status=404)
    after = one(conn, "UPDATE statute_section SET verified = true, verified_by = :u, verified_at = now() WHERE id = :id RETURNING *",
                {"u": admin.username, "id": section_id})
    audit(conn, actor=admin.username, actor_role=admin.role, action="law.verify", entity="statute_section", entity_id=section_id,
          before={"verified": before["verified"]}, after={"verified": True}, **audit_ctx(request))
    assert after is not None
    return after


def new_temp_password() -> str:
    return secrets.token_urlsafe(18)
