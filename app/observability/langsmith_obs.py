"""LangSmith Observability & Monitoring integration (graceful offline fallback).

Sets the current LangSmith environment variables (`LANGSMITH_TRACING`,
`LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`, `LANGSMITH_ENDPOINT`) and builds
PII-scrubbed `RunnableConfig` metadata/tags for every LangGraph invocation.
"""

from __future__ import annotations

import os
from typing import Any

from app.config import Settings
from app.observability.logging import get_logger, hash_employee_id

logger = get_logger("langsmith_obs")


def configure_langsmith(settings: Settings) -> dict[str, Any]:
    """Initialize LangSmith tracing environment variables safely."""
    os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project
    os.environ["LANGSMITH_ENDPOINT"] = settings.langsmith_endpoint
    if settings.langsmith_enabled:
        os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key.strip()
        os.environ["LANGSMITH_TRACING"] = "true"
        logger.info(
            "langsmith_tracing_enabled",
            project=settings.langsmith_project,
            endpoint=settings.langsmith_endpoint,
        )
    else:
        os.environ["LANGSMITH_TRACING"] = "false"
        logger.info(
            "langsmith_tracing_standby",
            project=settings.langsmith_project,
            reason="LANGSMITH_API_KEY not set or LANGSMITH_TRACING=false",
        )
    return get_langsmith_status(settings)


def get_langsmith_status(settings: Settings) -> dict[str, Any]:
    return {
        "enabled": settings.langsmith_enabled,
        "tracing_flag": settings.langsmith_tracing,
        "api_key_configured": bool(settings.langsmith_api_key.strip()),
        "project": settings.langsmith_project,
        "endpoint": settings.langsmith_endpoint,
        "dashboard_url": (
            f"https://smith.langchain.com/"
            if settings.langsmith_enabled
            else None
        ),
    }


def build_runnable_config(
    *,
    thread_id: str,
    request_id: str,
    employee_id: str,
    input_mode: str = "text",
    roles: list[str] | None = None,
    extra_tags: list[str] | None = None,
) -> dict[str, Any]:
    """Build LangChain/LangGraph RunnableConfig with PII-safe LangSmith tags & metadata."""
    tags = [
        "hr-it-helpdesk",
        f"mode:{input_mode}",
    ]
    if roles:
        tags.extend(f"role:{r}" for r in roles)
    if extra_tags:
        tags.extend(extra_tags)

    return {
        "configurable": {"thread_id": thread_id},
        "run_name": "hr_it_helpdesk_turn",
        "tags": tags,
        "metadata": {
            "request_id": request_id,
            "thread_id_hash": hash_employee_id(thread_id),
            "employee_id_hash": hash_employee_id(employee_id),
            "input_mode": input_mode,
        },
    }
