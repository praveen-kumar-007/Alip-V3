"""Print the size of the schema after each migration, measured on an empty database (embedded PostgreSQL).

    python scripts/schema_counts.py > ../docs/evidence/schema_counts.txt
"""

from __future__ import annotations

import contextlib
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pixeltable_pgserver as pgs
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from alembic import command

BACKEND = Path(__file__).resolve().parents[1]


def main() -> None:
    srv = pgs.get_server(BACKEND / ".pgtest", cleanup_mode=None)
    admin = make_url(srv.get_uri()).set(drivername="postgresql+psycopg")
    a = create_engine(admin, isolation_level="AUTOCOMMIT")
    with a.connect() as c:
        c.execute(text("DROP DATABASE IF EXISTS alip_counts WITH (FORCE)"))
        c.execute(text("CREATE DATABASE alip_counts"))
    url = admin.set(database="alip_counts").render_as_string(hide_password=False)
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    e = create_engine(url)

    def q(sql: str) -> list:
        with e.connect() as c:
            return list(c.execute(text(sql)).all())

    print("# Schema counts, measured by migrating an empty database revision by revision")
    print("server:", q("select version()")[0][0].split(",")[0])
    revisions = sorted(p.name[:4] for p in (BACKEND / "alembic" / "versions").glob("0*.py"))
    for rev in revisions:
        with contextlib.redirect_stderr(io.StringIO()):
            command.upgrade(cfg, rev)
        t = q("select count(*) from information_schema.tables where table_schema='alip' and table_type='BASE TABLE'")[0][0]
        v = q("select count(*) from information_schema.views where table_schema='alip'")[0][0]
        print(f"after revision {rev}: {t:>3} tables, {v:>3} views")
    print("pgvector:", q("select extversion from pg_extension where extname='vector'")[0][0])
    print("segment_code rows:", q("select count(*) from alip.segment_code")[0][0], dict(q("select family, count(*) from alip.segment_code group by 1 order by 1")))
    print("required codes:", q("select count(*) from alip.segment_code where is_required")[0][0])
    print("statuses:", [r[0] for r in q("select status from alip.status_value order by 1")])
    print("statute_section rows (total, verified):", tuple(q("select count(*), count(*) filter (where verified) from alip.statute_section")[0]))
    print("check views:", [r[0] for r in q("select table_name from information_schema.views where table_schema='alip' and table_name like 'check_%' order by 1")])
    print("triggers:", sorted({r[0] for r in q("select tgname from pg_trigger t join pg_class c on c.oid = t.tgrelid join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'alip' and not t.tgisinternal")}))
    e.dispose()
    with a.connect() as c:
        c.execute(text("DROP DATABASE IF EXISTS alip_counts WITH (FORCE)"))


if __name__ == "__main__":
    main()
