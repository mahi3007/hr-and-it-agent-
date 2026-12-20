"""JWT Identity Adapter for API sessions and short-lived MCP identity tokens."""

from __future__ import annotations

import time
import uuid
from typing import Any

import jwt


class InvalidIdentityToken(Exception):
    """Raised when a JWT or MCP identity token is missing, expired, or invalid."""


class JWTIdentityAdapter:
    def __init__(
        self,
        *,
        jwt_secret: str,
        mcp_secret: str,
        algorithm: str = "HS256",
        access_ttl_minutes: int = 30,
        mcp_ttl_seconds: int = 60,
    ) -> None:
        self._jwt_secret = jwt_secret
        self._mcp_secret = mcp_secret
        self._algorithm = algorithm
        self._access_ttl_seconds = access_ttl_minutes * 60
        self._mcp_ttl_seconds = mcp_ttl_seconds

    def create_access_token(self, employee_id: str, name: str, roles: list[str]) -> tuple[str, int]:
        now = int(time.time())
        payload = {
            "sub": employee_id,
            "name": name,
            "roles": roles,
            "aud": "helpdesk-api",
            "iat": now,
            "exp": now + self._access_ttl_seconds,
            "jti": str(uuid.uuid4()),
        }
        token = jwt.encode(payload, self._jwt_secret, algorithm=self._algorithm)
        return token, self._access_ttl_seconds

    def verify_access_token(self, token: str) -> dict[str, Any]:
        try:
            payload = jwt.decode(
                token,
                self._jwt_secret,
                algorithms=[self._algorithm],
                audience="helpdesk-api",
                options={"require": ["sub", "exp", "iat", "aud"]},
            )
            if not payload.get("sub"):
                raise InvalidIdentityToken("Missing subject claim.")
            return payload
        except jwt.PyJWTError as exc:
            raise InvalidIdentityToken("Invalid or expired access token.") from exc

    def mint_mcp_token(self, employee_id: str, roles: list[str], ttl_seconds: int | None = None) -> str:
        now = int(time.time())
        ttl = ttl_seconds if ttl_seconds is not None else self._mcp_ttl_seconds
        payload = {
            "sub": employee_id,
            "roles": roles,
            "aud": "helpdesk-mcp",
            "iat": now,
            "exp": now + ttl,
            "jti": str(uuid.uuid4()),
        }
        return jwt.encode(payload, self._mcp_secret, algorithm=self._algorithm)
