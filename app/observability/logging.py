"""Structured JSON logging with employee ID hashing and secret scrubbing."""

from __future__ import annotations

import hashlib
import logging
import re
import sys
from typing import Any

import structlog

_SECRET_PATTERNS = re.compile(
    r"(?i)(bearer\s+[A-Za-z0-9\-._~+/]+=*|api[_-]?key[\"']?\s*[:=]\s*[\"']?\S+|"
    r"password[\"']?\s*[:=]\s*[\"']?\S+|sk-[A-Za-z0-9\-_]{10,}|eyJ[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+)"
)


def hash_employee_id(employee_id: str | None) -> str | None:
    if not employee_id:
        return None
    return hashlib.sha256(employee_id.encode("utf-8")).hexdigest()[:12]


def _scrub_value(value: Any) -> Any:
    if isinstance(value, str):
        return _SECRET_PATTERNS.sub("[REDACTED]", value)
    if isinstance(value, dict):
        return {
            k: ("[REDACTED]" if any(s in k.lower() for s in ("password", "secret", "token", "api_key")) else _scrub_value(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_scrub_value(v) for v in value]
    return value


def _scrub_processor(_logger: Any, _name: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    return _scrub_value(event_dict)


def configure_logging(log_level: str = "INFO") -> None:
    level = getattr(logging, log_level.upper(), logging.INFO)
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=level)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.add_log_level,
            _scrub_processor,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str = "helpdesk") -> structlog.BoundLogger:
    return structlog.get_logger(name)
