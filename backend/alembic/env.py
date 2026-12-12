"""Alembic environment. Forward-only, SQL-first migrations; the version table lives in schema public."""

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import get_settings


def run_migrations_online() -> None:
    url = context.config.get_main_option("sqlalchemy.url") or get_settings().database_url
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, version_table_schema="public", transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    raise RuntimeError("offline migrations are not supported: the revisions run SQL files against a live database")
run_migrations_online()
