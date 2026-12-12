"""Test fixtures. Every test runs against a REAL PostgreSQL 16 with pgvector; nothing is mocked at the
database level, because the design lives in constraints, triggers and views.

Where the server comes from:
  * CI / Docker:  set ALIP_TEST_ADMIN_URL=postgresql+psycopg://postgres:postgres@localhost:5432/postgres
  * a developer machine without Docker: the dev dependency `pixeltable-pgserver` starts an embedded
    PostgreSQL 16 + pgvector under backend/.pgtest (no installation, no admin rights).

Two template databases are built once per session by running the Alembic migrations:
  * alip_tpl_core  at revision 0002: the tested core of Appendix C exactly as specified (25 tables, 17 views)
  * alip_tpl_full  at head: the whole v3 schema
Each test gets its own database cloned from a template, so tests cannot affect one another.

ALL DATA CREATED IN TESTS IS SYNTHETIC. No real case paper is used or imitated as real.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

from alembic import command

BACKEND = Path(__file__).resolve().parents[1]


def _admin_url() -> str:
    url = os.environ.get("ALIP_TEST_ADMIN_URL")
    if url:
        return url
    import pixeltable_pgserver as pgserver  # dev dependency, embedded PostgreSQL 16 + pgvector

    # ALIP_TEST_PGDIR lets two test runs (for example two reviewers) use separate embedded servers
    data = Path(os.environ.get("ALIP_TEST_PGDIR") or BACKEND / ".pgtest")
    data.mkdir(parents=True, exist_ok=True)
    server = pgserver.get_server(data, cleanup_mode="stop")
    raw = make_url(server.get_uri())
    return raw.set(drivername="postgresql+psycopg").render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def admin_url() -> str:
    return _admin_url()


def _db_url(admin_url: str, name: str) -> str:
    return make_url(admin_url).set(database=name).render_as_string(hide_password=False)


def _recreate(admin_url: str, name: str, template: str | None = None) -> None:
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        c.execute(text(f'CREATE DATABASE "{name}"' + (f' TEMPLATE "{template}"' if template else "")))
    admin.dispose()


def _migrate(url: str, revision: str) -> None:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, revision)


@pytest.fixture(scope="session")
def templates(admin_url: str) -> Iterator[dict[str, str]]:
    out = {}
    # the process id keeps two test sessions on one server from rebuilding each other's templates
    for name, rev in ((f"alip_tpl_core_{os.getpid()}", "0002"), (f"alip_tpl_full_{os.getpid()}", "head")):
        _recreate(admin_url, name)
        _migrate(_db_url(admin_url, name), rev)
        out[rev] = name
    yield out
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        for name in out.values():
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


def _clone(admin_url: str, template: str) -> Iterator[Engine]:
    from app.db.session import make_engine

    name = f"alip_t_{uuid.uuid4().hex[:12]}"
    _recreate(admin_url, name, template)
    engine = make_engine(_db_url(admin_url, name))
    try:
        yield engine
    finally:
        engine.dispose()
        admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(scope="module")
def core_engine(admin_url: str, templates: dict[str, str]) -> Iterator[Engine]:
    """The tested core only (revision 0002). Module-scoped: the T1-T7 tests tell one story in order."""
    yield from _clone(admin_url, templates["0002"])


@pytest.fixture()
def engine(admin_url: str, templates: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    """A fresh full-schema database and a fresh data directory for one test."""
    from app import config
    from app.db import session

    monkeypatch.setenv("ALIP_ENV", "test")
    monkeypatch.setenv("ALIP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ALIP_RENDER_DPI", "72")
    monkeypatch.setenv("ALIP_OCR_ENGINES", '["pdftext","paddle"]')   # "paddle" is replaced by a stand-in in tests/synth.py
    # the synthetic PDFs are typed; the stories need them read by the stand-in engine too, to prove the comparison.
    # tests/test_typed_pages.py switches this back on.
    monkeypatch.setenv("ALIP_OCR_TRUST_TYPED_TEXT", "false")
    monkeypatch.setenv("ALIP_EMBEDDER", "hashing")
    monkeypatch.setenv("ALIP_LLM_ENABLED", "false")
    monkeypatch.setenv("ALIP_LLM_USE_BATCH", "false")         # the tests' stand-in model answers live; the batch path has its own test
    config.get_settings.cache_clear()
    for eng in _clone(admin_url, templates["head"]):
        session.set_engine(eng)
        try:
            yield eng
        finally:
            session.set_engine(None)
            config.get_settings.cache_clear()
