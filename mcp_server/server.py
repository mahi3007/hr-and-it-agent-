"""Isolated FastMCP Streamable HTTP server with JWT verification & JTI replay protection.

Holds ONLY the read-only `MCP_DB_URL` (`helpdesk_mcp_ro` role).
Never exposes unauthenticated access to any employee record.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from typing import Any

import jwt
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from app.db.repositories import ReadOnlyEmployeeRepository
from app.db.session import close_all_pools, get_pool
from mcp_server.tools import current_identity_var, register_tools

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
logger = logging.getLogger("mcp_server")

MCP_DB_URL = os.environ.get("MCP_DB_URL", "")
MCP_IDENTITY_SECRET = os.environ.get("MCP_IDENTITY_SECRET", "")
JWT_ALGORITHM = os.environ.get("JWT_ALGORITHM", "HS256")
MCP_AUDIENCE = "helpdesk-mcp"
REPLAY_WINDOW_SECONDS = 120


class ReplayCache:
    """Thread-safe bounded JTI replay cache for short-lived MCP identity tokens."""

    def __init__(self, max_size: int = 10000) -> None:
        self._seen: OrderedDict[str, float] = OrderedDict()
        self._lock = threading.Lock()
        self._max_size = max_size

    def check_and_mark(self, jti: str, exp: float) -> bool:
        """Returns True if token jti is fresh and recorded; False if replayed."""
        now = time.time()
        with self._lock:
            # Evict expired entries from front
            expired_keys = [k for k, v in self._seen.items() if v < now]
            for k in expired_keys:
                self._seen.pop(k, None)
            if jti in self._seen:
                return False
            self._seen[jti] = max(exp, now + REPLAY_WINDOW_SECONDS)
            while len(self._seen) > self._max_size:
                self._seen.popitem(last=False)
            return True


replay_cache = ReplayCache()


def verify_mcp_bearer(auth_header: str | None, *, mark_replay: bool = False) -> dict[str, Any]:
    if not auth_header or not auth_header.lower().startswith("bearer "):
        raise PermissionError("Missing Bearer token.")
    token = auth_header.split(" ", 1)[1].strip()
    if not MCP_IDENTITY_SECRET:
        raise PermissionError("MCP_IDENTITY_SECRET is not configured.")
    try:
        payload = jwt.decode(
            token,
            MCP_IDENTITY_SECRET,
            algorithms=[JWT_ALGORITHM],
            audience=MCP_AUDIENCE,
            options={"require": ["sub", "exp", "iat", "aud", "jti"]},
        )
    except jwt.PyJWTError as exc:
        raise PermissionError(f"Invalid MCP identity token: {exc}") from exc

    jti = str(payload["jti"])
    if mark_replay and not replay_cache.check_and_mark(jti, float(payload["exp"])):
        raise PermissionError("MCP identity token replay detected.")

    return {
        "employee_id": str(payload["sub"]),
        "roles": list(payload.get("roles", ["employee"])),
        "jti": jti,
    }


def build_app() -> Starlette:
    if not MCP_DB_URL:
        raise RuntimeError("MCP_DB_URL is required for mcp_server.")

    pool = get_pool(MCP_DB_URL, min_size=1, max_size=8)
    repo = ReadOnlyEmployeeRepository(pool)

    mcp = FastMCP(
        "hr-it-helpdesk-mcp",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=["mcp-server:8100", "localhost:8100", "127.0.0.1:8100", "mcp-server:*", "localhost:*"],
        ),
    )
    register_tools(mcp, repo)
    mcp_http_app = mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(_app: Starlette):
        logger.info("mcp_server starting (read-only Postgres views)")
        async with mcp.session_manager.run():
            yield
        close_all_pools()
        logger.info("mcp_server stopped")

    async def health(_request: Request) -> JSONResponse:
        try:
            with pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
            return JSONResponse({"status": "ok", "service": "mcp-server"})
        except Exception as exc:
            logger.error("mcp_server healthcheck failed: %s", exc)
            return JSONResponse({"status": "error"}, status_code=503)

    class MCPAuthMiddleware:
        def __init__(self, app: Any) -> None:
            self.app = app

        async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
            if scope["type"] != "http":
                await self.app(scope, receive, send)
                return
            path = scope.get("path", "")
            if path == "/health":
                await self.app(scope, receive, send)
                return
            headers = dict(scope.get("headers", []))
            auth_raw = headers.get(b"authorization")
            auth_header = auth_raw.decode("latin-1") if auth_raw else None

            # Buffer request body briefly to check if this is a `tools/call` invocation
            # (streamable HTTP sends initialize + notifications/initialized + tools/call
            # within a single session; JTI replay protection enforces 1 tools/call per JWT).
            is_tool_call = False
            replay_messages: list[dict[str, Any]] = []
            if scope.get("method") == "POST":
                body_chunks: list[bytes] = []
                more = True
                while more:
                    msg = await receive()
                    replay_messages.append(msg)
                    body_chunks.append(msg.get("body", b""))
                    more = msg.get("more_body", False)
                full_body = b"".join(body_chunks)
                if b'"tools/call"' in full_body or b"'tools/call'" in full_body:
                    is_tool_call = True

                async def replay_receive() -> dict[str, Any]:
                    if replay_messages:
                        return replay_messages.pop(0)
                    return {"type": "http.request", "body": b"", "more_body": False}

                next_receive = replay_receive
            else:
                next_receive = receive

            try:
                identity = verify_mcp_bearer(auth_header, mark_replay=is_tool_call)
            except PermissionError as exc:
                response = JSONResponse({"error": str(exc)}, status_code=401)
                await response(scope, next_receive, send)
                return

            ctx_token = current_identity_var.set(identity)
            try:
                await self.app(scope, next_receive, send)
            finally:
                current_identity_var.reset(ctx_token)

    app = Starlette(
        routes=[
            Route("/health", health, methods=["GET"]),
            Mount("/", app=mcp_http_app),
        ],
        lifespan=lifespan,
    )
    app.add_middleware(MCPAuthMiddleware)
    return app


app = build_app()
