"""MCP client adapter using streamable HTTP with per-turn signed identity tokens."""

from __future__ import annotations

import json
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.adapters.jwt_identity import JWTIdentityAdapter
from app.observability.logging import get_logger
from app.observability.metrics import TOOL_CALLS

logger = get_logger("mcp_client")

MAX_RESULT_CHARS = 12000


class MCPClientAdapter:
    def __init__(self, server_url: str, identity: JWTIdentityAdapter, token_ttl_seconds: int = 60) -> None:
        self._server_url = server_url
        self._identity = identity
        self._token_ttl = token_ttl_seconds

    async def call_tool(
        self,
        tool_name: str,
        args: dict[str, Any],
        employee_id: str,
        roles: list[str],
    ) -> dict[str, Any]:
        # Mint a fresh single-use 60s JWT with jti bound strictly to the authenticated caller
        token = self._identity.mint_mcp_token(employee_id, roles, ttl_seconds=self._token_ttl)
        headers = {"Authorization": f"Bearer {token}"}
        try:
            async with httpx.AsyncClient(headers=headers, timeout=30.0) as http_client:
                async with streamable_http_client(self._server_url, http_client=http_client) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        result = await session.call_tool(tool_name, arguments=args)
            TOOL_CALLS.labels(tool=tool_name, outcome="ok").inc()
            return self._parse_result(result)
        except Exception as exc:
            TOOL_CALLS.labels(tool=tool_name, outcome="error").inc()
            logger.error("mcp_call_failed", tool=tool_name, error=str(exc))
            raise

    @staticmethod
    def _parse_result(result: Any) -> dict[str, Any]:
        structured = getattr(result, "structuredContent", None)
        if isinstance(structured, dict):
            raw_text = json.dumps(structured, default=str)
            if len(raw_text) > MAX_RESULT_CHARS:
                return {"truncated": True, "summary": raw_text[:MAX_RESULT_CHARS]}
            return structured

        content = getattr(result, "content", None) or []
        parts: list[str] = []
        for item in content:
            text = getattr(item, "text", None)
            if text:
                parts.append(text)
        joined = "\n".join(parts)[:MAX_RESULT_CHARS]
        try:
            parsed = json.loads(joined)
            return parsed if isinstance(parsed, dict) else {"result": parsed}
        except Exception:
            return {"text": joined}
