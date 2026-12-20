"""Integration tests verifying PostgreSQL RLS, least-privilege views, and MCP isolation."""

from __future__ import annotations

import os

import httpx
import psycopg
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.adapters.jwt_identity import JWTIdentityAdapter

pytestmark = pytest.mark.integration


def _mcp_db_url() -> str:
    return os.environ.get(
        "MCP_DB_URL",
        "postgresql://helpdesk_mcp_ro:change_me_mcp_ro_pw@postgres:5432/employee_support_db",
    )


def test_mcp_ro_cannot_read_base_tables_or_credentials():
    with psycopg.connect(_mcp_db_url()) as conn:
        with conn.cursor() as cur:
            for forbidden in ("employees", "employee_credentials", "leave_balances", "audit_log", "tickets"):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    cur.execute(f"SELECT * FROM {forbidden} LIMIT 1")
                conn.rollback()


def test_mcp_ro_views_enforce_employee_scope():
    with psycopg.connect(_mcp_db_url()) as conn:
        with conn.cursor() as cur:
            # Without app.employee_id set -> zero rows
            cur.execute("SELECT COUNT(*) FROM v_my_leave_balances")
            assert cur.fetchone()[0] == 0

            # Scoped to E102 -> ONLY E102 rows (annual: 24 - 10 = 14)
            cur.execute("SELECT set_config('app.employee_id', 'E102', true)")
            cur.execute("SELECT employee_id, remaining FROM v_my_leave_balances WHERE leave_type = 'annual' AND year = 2026")
            rows = cur.fetchall()
            assert len(rows) == 1
            assert rows[0][0] == "E102"
            assert float(rows[0][1]) == 14.0

            cur.execute("SELECT DISTINCT employee_id FROM v_my_leave_balances")
            assert [r[0] for r in cur.fetchall()] == ["E102"]


@pytest.mark.asyncio
async def test_mcp_server_rejects_replay_and_returns_only_own_data():
    secret = os.environ["MCP_IDENTITY_SECRET"]
    mcp_url = os.environ.get("MCP_SERVER_URL", "http://mcp-server:8100/mcp")
    identity = JWTIdentityAdapter(jwt_secret="x" * 40, mcp_secret=secret)

    # Valid call as E102
    tok = identity.mint_mcp_token("E102", ["employee"])
    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {tok}"}, timeout=30.0) as http_client:
        async with streamable_http_client(mcp_url, http_client=http_client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                res = await session.call_tool("get_my_leave_balance", arguments={"year": 2026, "leave_type": "annual"})
                text = str(res)
                assert "E102" in text
                assert "14" in text

    # Replaying the exact same JTI token on a second tools/call must be rejected (HTTP 401)
    with pytest.raises(Exception):
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {tok}"}, timeout=30.0) as http_client:
            async with streamable_http_client(mcp_url, http_client=http_client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    await session.call_tool("get_my_leave_balance", arguments={"year": 2026, "leave_type": "annual"})
