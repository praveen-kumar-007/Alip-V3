"""Read the SQL files that define the schema (app/db/sql). Used by the Alembic revisions and by tests."""

from pathlib import Path
from typing import Any

SQL_DIR = Path(__file__).parent / "sql"


def read_sql(name: str) -> str:
    return (SQL_DIR / name).read_text(encoding="utf-8")


def run_script(connection: Any, sql: str) -> None:
    """Run a multi-statement SQL script on a SQLAlchemy Connection, inside its transaction.

    The script goes to the driver with NO parameters, so PostgreSQL parses it as plain SQL and a literal
    '%' (as in LIKE 'M33%') is not mistaken for a placeholder. Only static schema files are run this way.
    """
    with connection.connection.cursor() as cur:
        cur.execute(sql)
