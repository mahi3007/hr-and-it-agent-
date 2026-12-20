"""Async-safe psycopg connection pool helper."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

_POOLS: dict[str, ConnectionPool] = {}


def get_pool(conninfo: str, min_size: int = 1, max_size: int = 10) -> ConnectionPool:
    pool = _POOLS.get(conninfo)
    if pool is None:
        pool = ConnectionPool(
            conninfo=conninfo,
            min_size=min_size,
            max_size=max_size,
            kwargs={"row_factory": dict_row, "autocommit": False},
            open=True,
        )
        _POOLS[conninfo] = pool
    return pool


def close_all_pools() -> None:
    for pool in list(_POOLS.values()):
        pool.close()
    _POOLS.clear()


@contextmanager
def scoped_connection(
    pool: ConnectionPool,
    employee_id: str | None = None,
    *,
    admin_mode: bool = False,
) -> Generator[psycopg.Connection[Any], None, None]:
    """Open a transaction with Postgres SET LOCAL session context for RLS & views."""
    with pool.connection() as conn:
        with conn.cursor() as cur:
            if employee_id:
                cur.execute("SELECT set_config('app.employee_id', %s, true)", (employee_id,))
            else:
                cur.execute("SELECT set_config('app.employee_id', '', true)")
            cur.execute(
                "SELECT set_config('app.admin_mode', %s, true)",
                ("on" if admin_mode else "off",),
            )
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
