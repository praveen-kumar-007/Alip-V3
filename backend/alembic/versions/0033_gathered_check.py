"""The seizure item check: ALIP gathers, Claude decides (D-46)

The schema is SQL-first: this revision runs app/db/sql/0033_gathered_check.sql unchanged, so the file a lawyer or
reviewer reads is exactly what the database received.
"""

from alembic import op

from app.db.sqlfiles import read_sql, run_script

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    run_script(op.get_bind(), read_sql("0033_gathered_check.sql"))


def downgrade() -> None:
    # Deliberately not implemented: a downgrade would drop tables that hold case papers.
    # Restore from a backup instead (docs/RUNBOOK.md).
    raise RuntimeError("ALIP v3 migrations are forward-only; restore from backup to go back")
