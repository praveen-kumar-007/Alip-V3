"""Passwords, sessions and roles.

* Passwords: argon2id (argon2-cffi defaults, the OWASP-recommended family). Only the hash is stored.
* Sessions: an opaque 256-bit random token in an HttpOnly, SameSite=Strict cookie. The database stores only
  the SHA-256 of the token, so a database leak does not leak live sessions. Sessions are revocable.
* CSRF: every state-changing request must repeat the session's CSRF token in the X-CSRF-Token header.
* Lockout: after N failed logins the account is locked for M minutes (settings).
* An unknown username costs the same hashing time as a wrong password, so timing does not reveal accounts.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy import Connection

from app.config import get_settings
from app.db.session import execute, one

ROLES = ("reader", "reviewer", "administrator")       # each role includes the ones before it
SESSION_COOKIE = "alip_session"
CSRF_COOKIE = "alip_csrf"
CSRF_HEADER = "x-csrf-token"

_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash("timing-equaliser-not-a-real-password")
_USERNAME = re.compile(r"^[a-z0-9_.-]{3,40}$")


@dataclass(frozen=True)
class User:
    id: int
    username: str
    full_name: str
    role: str
    must_change_password: bool = False

    def has_role(self, minimum: str) -> bool:
        return ROLES.index(self.role) >= ROLES.index(minimum)


class AuthError(Exception):
    """Login refused. The message is safe to show; it never says which part was wrong."""


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def password_problems(password: str, username: str = "") -> list[str]:
    s = get_settings()
    problems = []
    if len(password) < s.password_min_length:
        problems.append(f"at least {s.password_min_length} characters")
    if len(password) > 256:
        problems.append("at most 256 characters")
    if username and username.lower() in password.lower():
        problems.append("must not contain the user name")
    if len(set(password)) < 4:
        problems.append("too repetitive")
    return problems


def valid_username(username: str) -> bool:
    return bool(_USERNAME.match(username))


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def login(conn: Connection, username: str, password: str, ip: str | None, user_agent: str | None) -> tuple[User, str, str]:
    """Check the password and open a session. Returns (user, session token, csrf token)."""
    s = get_settings()
    username = username.strip().lower()
    row = one(conn, "SELECT * FROM app_user WHERE username = :u", {"u": username}) if valid_username(username) else None
    now = datetime.now(UTC)
    if row is None or not row["is_active"]:
        _verify(_DUMMY_HASH, password)                       # same work as a real check
        raise AuthError("Wrong user name or password.")
    if row["locked_until"] and row["locked_until"] > now:
        _verify(_DUMMY_HASH, password)
        raise AuthError("Wrong user name or password.")       # same words as any refusal: a lock does not reveal the account
    if not _verify(row["password_hash"], password):
        failures = row["failed_logins"] + 1
        lock = now + timedelta(minutes=s.login_lock_minutes) if failures >= s.login_max_failures else None
        execute(conn, "UPDATE app_user SET failed_logins = :f, locked_until = :l WHERE id = :id",
                {"f": 0 if lock else failures, "l": lock, "id": row["id"]})
        raise AuthError("Wrong user name or password.")
    if _hasher.check_needs_rehash(row["password_hash"]):
        execute(conn, "UPDATE app_user SET password_hash = :h WHERE id = :id", {"h": hash_password(password), "id": row["id"]})
    execute(conn, "UPDATE app_user SET failed_logins = 0, locked_until = NULL WHERE id = :id", {"id": row["id"]})
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    execute(conn, """INSERT INTO app_session (token_sha256, user_id, csrf_token, expires_at, ip, user_agent)
                     VALUES (:t, :u, :c, :e, :ip, :ua)""",
            {"t": _sha(token), "u": row["id"], "c": csrf, "e": now + timedelta(hours=s.session_hours),
             "ip": ip, "ua": (user_agent or "")[:300]})
    return _user(row), token, csrf


def _verify(stored_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(stored_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def _user(row: dict[str, Any]) -> User:
    return User(row["id"], row["username"], row["full_name"], row["role"], row["must_change_password"])


def session_user(conn: Connection, token: str | None) -> tuple[User, str] | None:
    """The user behind a session cookie and the session's CSRF token, or None if the session is not valid."""
    if not token or len(token) > 200:
        return None
    s = get_settings()
    row = one(conn, """
        SELECT u.*, se.id AS session_id, se.csrf_token, se.last_seen_at
        FROM app_session se JOIN app_user u ON u.id = se.user_id
        WHERE se.token_sha256 = :t AND se.revoked_at IS NULL AND se.expires_at > now() AND u.is_active""",
              {"t": _sha(token)})
    if row is None:
        return None
    now = datetime.now(UTC)
    if now - row["last_seen_at"] > timedelta(minutes=s.session_idle_minutes):
        execute(conn, "UPDATE app_session SET revoked_at = now() WHERE id = :id", {"id": row["session_id"]})
        return None
    if now - row["last_seen_at"] > timedelta(seconds=60):         # do not write on every request
        execute(conn, "UPDATE app_session SET last_seen_at = now() WHERE id = :id", {"id": row["session_id"]})
    return _user(row), row["csrf_token"]


def csrf_ok(expected: str, presented: str | None) -> bool:
    return bool(presented) and hmac.compare_digest(expected, presented or "")


def logout(conn: Connection, token: str | None) -> None:
    if token:
        execute(conn, "UPDATE app_session SET revoked_at = now() WHERE token_sha256 = :t AND revoked_at IS NULL", {"t": _sha(token)})


def revoke_all_sessions(conn: Connection, user_id: int) -> None:
    execute(conn, "UPDATE app_session SET revoked_at = now() WHERE user_id = :u AND revoked_at IS NULL", {"u": user_id})


def create_user(conn: Connection, username: str, full_name: str, role: str, password: str, created_by: str,
                must_change_password: bool = True) -> int:
    username = username.strip().lower()
    if not valid_username(username):
        raise ValueError("user name: 3 to 40 characters from a-z, 0-9, dot, dash, underscore")
    if role not in ROLES:
        raise ValueError(f"role must be one of {', '.join(ROLES)}")
    problems = password_problems(password, username)
    if problems:
        raise ValueError("password: " + "; ".join(problems))
    row = one(conn, """INSERT INTO app_user (username, full_name, role, password_hash, must_change_password, created_by)
                       VALUES (:u, :n, :r, :h, :m, :c) RETURNING id""",
              {"u": username, "n": full_name.strip()[:120], "r": role, "h": hash_password(password),
               "m": must_change_password, "c": created_by})
    assert row is not None
    return int(row["id"])


def change_password(conn: Connection, user_id: int, new_password: str, username: str) -> None:
    problems = password_problems(new_password, username)
    current = one(conn, "SELECT password_hash FROM app_user WHERE id = :id", {"id": user_id})
    if current and _verify(current["password_hash"], new_password):
        problems.append("must differ from the current password")
    if problems:
        raise ValueError("password: " + "; ".join(problems))
    execute(conn, """UPDATE app_user SET password_hash = :h, must_change_password = false,
                     password_changed_at = now(), failed_logins = 0, locked_until = NULL WHERE id = :id""",
            {"h": hash_password(new_password), "id": user_id})
    revoke_all_sessions(conn, user_id)
