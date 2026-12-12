"""Database access. One engine per process; every query is parametrised SQL (never string-built).

The schema lives in PostgreSQL schema `alip`; `public` holds the pgvector extension.
`unit_of_work(actor)` opens a transaction and records who is acting in the session variable `alip.actor`,
which the tally history trigger reads.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Connection, Engine, create_engine, event, text

from app.config import get_settings

_engine: Engine | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = make_engine(get_settings().database_url)
    return _engine


def make_engine(url: str) -> Engine:
    # hide_parameters: a failed statement is logged without its values (they can be page text or names)
    engine = create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=10, future=True, hide_parameters=True)

    @event.listens_for(engine, "connect")
    def _set_search_path(dbapi_conn: Any, _record: Any) -> None:
        with dbapi_conn.cursor() as cur:
            cur.execute("SET search_path = alip, public")
            cur.execute("SET statement_timeout = '120s'")
        dbapi_conn.commit()

    return engine


def set_engine(engine: Engine | None) -> None:
    """Tests install their own engine."""
    global _engine
    _engine = engine


@contextmanager
def unit_of_work(actor: str = "system") -> Iterator[Connection]:
    """One transaction. Commits on success, rolls back on any error."""
    with get_engine().begin() as conn:
        conn.execute(text("SELECT set_config('alip.actor', :a, true)"), {"a": actor})
        yield conn


Row = Mapping[str, Any]


def rows(conn: Connection, sql: str, params: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text(sql), params or {}).mappings().all()]


def one(conn: Connection, sql: str, params: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    r = conn.execute(text(sql), params or {}).mappings().first()
    return dict(r) if r is not None else None


def scalar(conn: Connection, sql: str, params: Mapping[str, Any] | None = None) -> Any:
    return conn.execute(text(sql), params or {}).scalar()


def execute(conn: Connection, sql: str, params: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None) -> int:
    result = conn.execute(text(sql), params or {})
    return result.rowcount or 0


def vector_literal(vec: Sequence[float]) -> str:
    """pgvector text form. Bound as a parameter and cast with ::vector in the SQL."""
    return "[" + ",".join(f"{float(x):.6f}" for x in vec) + "]"
