"""SQLAlchemy engine and session management.

This module holds *only* connection plumbing — no models, no domain logic — so
it can be imported from anywhere without pulling in the ORM or ETL layers.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

DEFAULT_DB_URL = "sqlite:///./starboard_crm.db"


def get_engine(db_url: str = DEFAULT_DB_URL):
    """Create a SQLAlchemy engine. SQLite needs check_same_thread=False so the
    Flask dev server (and background pipeline threads) can share one engine."""
    kwargs: dict = {}
    if db_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    return create_engine(db_url, pool_pre_ping=True, **kwargs)


@contextmanager
def get_session(engine) -> Generator[Session, None, None]:
    """Transactional session scope: commit on success, rollback on error."""
    Session_ = sessionmaker(bind=engine)
    session = Session_()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
