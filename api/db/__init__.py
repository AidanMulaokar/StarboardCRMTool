"""Database package: connection/session management and schema startup.

- ``api.db.session``  — engine + session helpers (no domain knowledge)
- ``api.db.init_db``  — idempotent schema creation + additive migrations, and
  the CLI entry point (``python -m api.db.init_db``) that initializes the
  local SQLite database.

Import from the submodules directly, e.g. ``from api.db.session import get_engine``.
"""
