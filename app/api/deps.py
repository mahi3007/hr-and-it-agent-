"""Shared FastAPI dependencies: JWT authentication, RBAC, and per-user rate limiting."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.adapters.jwt_identity import InvalidIdentityToken

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class AuthenticatedUser:
    employee_id: str
    name: str
    roles: list[str]

    @property
    def is_hr_admin(self) -> bool:
        return "hr_admin" in self.roles

    @property
    def is_it_admin(self) -> bool:
        return "it_admin" in self.roles

    @property
    def is_admin(self) -> bool:
        return self.is_hr_admin or self.is_it_admin


class SlidingWindowRateLimiter:
    def __init__(self, max_requests: int = 30, window_seconds: int = 60) -> None:
        self._max = max_requests
        self._window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self._window
        with self._lock:
            q = self._hits[key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self._max:
                retry_after = int(max(1, self._window - (now - q[0])))
                return False, retry_after
            q.append(now)
            return True, 0


def get_container(request: Request) -> Any:
    return request.app.state.container


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> AuthenticatedUser:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization Bearer token.",
        )
    identity = request.app.state.container.identity
    try:
        payload = identity.verify_access_token(credentials.credentials)
    except InvalidIdentityToken as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc
    return AuthenticatedUser(
        employee_id=str(payload["sub"]),
        name=str(payload.get("name", payload["sub"])),
        roles=list(payload.get("roles", ["employee"])),
    )


def require_hr_admin(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if not user.is_hr_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="HR Admin role is required for this action.",
        )
    return user


def require_admin(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="HR Admin or IT Admin role is required for this action.",
        )
    return user


def enforce_rate_limit(
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> AuthenticatedUser:
    limiter: SlidingWindowRateLimiter = request.app.state.container.rate_limiter
    allowed, retry_after = limiter.allow(user.employee_id)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please slow down.",
            headers={"Retry-After": str(retry_after)},
        )
    return user
