"""Single source of truth for DataMind metadata PostgreSQL DSNs and connections.

Standard library only at import time (no top-level ``psycopg2`` import) so
pure-logic modules such as ``datamind.wiki`` and ``datamind.wiki_projection``
can import these helpers without requiring a database driver at import time.
"""
from __future__ import annotations

from contextlib import contextmanager
import os
from typing import Any, Iterator

DEFAULT_META_WRITE_DSN = (
    "host=127.0.0.1 port=5432 dbname=datamind_meta "
    "user=datamind_app password=datamind_app_dev"
)
DEFAULT_META_READ_DSN = (
    "host=127.0.0.1 port=5432 dbname=datamind_meta "
    "user=readonly_user password=readonly_dev"
)
DEFAULT_QUERY_PASSWORD = "readonly_dev"


def meta_write_dsn(*, env_keys: tuple[str, ...] = ("DATAMIND_META_WRITE_DSN",)) -> str:
    """Return the application read/write DSN for ``datamind_meta``.

    Checks ``env_keys`` in order, then falls back to ``DEFAULT_META_WRITE_DSN``.
    """
    for key in env_keys:
        value = os.environ.get(key)
        if value:
            return value
    return DEFAULT_META_WRITE_DSN


def meta_read_dsn(*, env_keys: tuple[str, ...] = ("DATAMIND_META_DSN",)) -> str:
    """Return the read-only DSN for ``datamind_meta``.

    Checks ``env_keys`` in order, then falls back to ``DEFAULT_META_READ_DSN``.
    """
    for key in env_keys:
        value = os.environ.get(key)
        if value:
            return value
    return DEFAULT_META_READ_DSN


@contextmanager
def db_connection(
    dsn: str,
    *,
    isolation_level: str | None = None,
    readonly: bool | None = None,
    **connect_kwargs: Any,
) -> Iterator[Any]:
    """Open a PostgreSQL connection, manage its transaction, and always close it.

    Unlike bare ``with psycopg2.connect(dsn) as conn:`` (which only commits or
    rolls back the transaction and leaves the socket open until GC), this helper
    both manages the transaction and deterministically closes the connection.
    """
    import psycopg2

    conn = psycopg2.connect(dsn, **connect_kwargs)
    try:
        if isolation_level is not None or readonly is not None:
            session_kwargs: dict[str, Any] = {}
            if isolation_level is not None:
                session_kwargs["isolation_level"] = isolation_level
            if readonly is not None:
                session_kwargs["readonly"] = readonly
            conn.set_session(**session_kwargs)
        with conn:
            yield conn
    finally:
        close = getattr(conn, "close", None)
        if callable(close):
            close()


@contextmanager
def db_cursor(
    dsn: str,
    *,
    dict_rows: bool = True,
    isolation_level: str | None = None,
    readonly: bool | None = None,
    **connect_kwargs: Any,
) -> Iterator[Any]:
    """Open a managed PostgreSQL transaction and yield a cursor.

    Uses ``RealDictCursor`` by default (``dict_rows=True``); pass
    ``dict_rows=False`` for tuple rows.
    """
    with db_connection(
        dsn,
        isolation_level=isolation_level,
        readonly=readonly,
        **connect_kwargs,
    ) as conn:
        if dict_rows:
            from psycopg2.extras import RealDictCursor

            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                yield cur
        else:
            with conn.cursor() as cur:
                yield cur
