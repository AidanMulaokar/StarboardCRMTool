"""Database startup: create tables, run additive migrations, backfill.

Run directly to (re)initialize the local SQLite database — this is what the
top-level ``start.sh`` invokes before launching the backend:

    python -m api.db.init_db                 # uses DATABASE_URL or the sqlite default
    python -m api.db.init_db --db-url ...     # override the target database
"""
from __future__ import annotations

import argparse
import os

from sqlalchemy import inspect, select, text

from api.db.session import DEFAULT_DB_URL, get_engine, get_session
from api.etl.db import canonical_company_key
from api.models import Base, Company

# Additive, idempotent migrations for columns added after a table already exists.
# create_all() only issues CREATE TABLE IF NOT EXISTS, so it never alters an existing
# table. Each entry: table -> {column: "<DDL type + default>"}. Applied on every startup
# so a long-lived DB self-heals on schema drift instead of crashing on a missing column.
_ADDITIVE_COLUMNS: dict[str, dict[str, str]] = {
    "company": {"canonical_name": "TEXT NOT NULL DEFAULT ''"},
    "contact": {
        # SQLite forbids a CURRENT_TIMESTAMP default on ADD COLUMN, so add nullable
        # and backfill from created_at below.
        "updated_at": "TIMESTAMP",
    },
    "vendor_coverage": {
        "rate_amount": "FLOAT",
        "rate_currency": "VARCHAR(8)",
        "rate_unit": "TEXT",
        "updated_at": "TIMESTAMP",
    },
}


def _apply_additive_migrations(engine) -> None:
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table, columns in _ADDITIVE_COLUMNS.items():
            if table not in existing_tables:
                continue  # create_all handled it with the full, current schema
            present = {c["name"] for c in inspector.get_columns(table)}
            for column, ddl in columns.items():
                if column not in present:
                    conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {column} {ddl}'))

    # Backfill canonical_name for rows that predate the column.
    with get_session(engine) as session:
        for company in session.execute(
            select(Company).where((Company.canonical_name == "") | (Company.canonical_name.is_(None)))
        ).scalars():
            company.canonical_name = canonical_company_key(company.name)

    # Backfill updated_at from created_at for rows that predate the column.
    with engine.begin() as conn:
        for table in ("contact", "vendor_coverage"):
            if table in existing_tables:
                conn.execute(text(
                    f"UPDATE {table} SET updated_at = created_at WHERE updated_at IS NULL"
                ))


def init_db(engine) -> None:
    """Create all tables if they don't exist, then apply additive migrations.

    Works for both SQLite and PostgreSQL. create_all() never alters existing tables,
    so columns added in later versions are backfilled by _apply_additive_migrations.
    """
    Base.metadata.create_all(engine)
    _apply_additive_migrations(engine)


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize the Starboard CRM database.")
    parser.add_argument(
        "--db-url",
        default=os.environ.get("DATABASE_URL", DEFAULT_DB_URL),
        help=f"DB connection URL (default: {DEFAULT_DB_URL})",
    )
    args = parser.parse_args()

    engine = get_engine(args.db_url)
    init_db(engine)
    print(f"✓ Database ready: {args.db_url}")


if __name__ == "__main__":
    main()
