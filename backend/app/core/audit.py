"""The audit log: who did what, when, and what the value was before.

The table is append-only and hash-chained in the database (0003_platform.sql): UPDATE, DELETE and TRUNCATE
are refused by triggers, and view check_audit_chain_broken recomputes every hash. Application code can
therefore only add rows. Call `audit()` in the SAME transaction as the change it describes, so a change
without its audit row cannot be committed.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Connection

from app.db.session import execute


def _plain(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items() if k not in ("embedding", "password_hash", "words_json", "text")}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


def audit(conn: Connection, *, actor: str, action: str, entity: str, entity_id: Any = None,
          case_id: int | None = None, before: Any = None, after: Any = None, actor_role: str | None = None,
          ip: str | None = None, request_id: str | None = None) -> None:
    execute(conn, """
        INSERT INTO audit_log (actor, actor_role, action, entity, entity_id, case_id, before, after, ip, request_id, row_hash)
        VALUES (:actor, :role, :action, :entity, :eid, :case_id, CAST(:before AS jsonb), CAST(:after AS jsonb), :ip, :rid, '')""",
            {"actor": actor, "role": actor_role, "action": action, "entity": entity,
             "eid": None if entity_id is None else str(entity_id), "case_id": case_id,
             "before": None if before is None else json.dumps(_plain(before), ensure_ascii=False),
             "after": None if after is None else json.dumps(_plain(after), ensure_ascii=False),
             "ip": ip, "rid": request_id})
