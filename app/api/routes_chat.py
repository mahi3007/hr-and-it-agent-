"""Chat routes: POST /chat and POST /chat/stream (sentence-gated SSE via custom events)."""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser, enforce_rate_limit, get_container
from app.api.sse import SSE_HEADERS, format_sse_event
from app.observability.langsmith_obs import build_runnable_config
from app.observability.logging import get_logger, hash_employee_id
from app.observability.metrics import SSE_DISCONNECTS, TOTAL_MS

router = APIRouter(tags=["chat"])
logger = get_logger("routes_chat")


class ResumeAction(BaseModel):
    draft_id: str
    action: Literal["confirm", "cancel"]
    draft_hash: str | None = None


class ChatRequest(BaseModel):
    message: str | None = Field(default=None, max_length=4000)
    thread_id: str | None = Field(default=None, max_length=80)
    input_mode: Literal["text", "voice"] = "text"
    resume: ResumeAction | None = None


def _build_initial_input(
    body: ChatRequest,
    user: AuthenticatedUser,
    request_id: str,
    thread_id: str,
) -> Any:
    if body.resume is not None:
        return Command(
            resume={
                "draft_id": body.resume.draft_id,
                "action": body.resume.action,
                "draft_hash": body.resume.draft_hash,
            }
        )
    if not body.message or not body.message.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Either 'message' or 'resume' must be provided.",
        )
    return {
        "request_id": request_id,
        "thread_id": thread_id,
        "employee_id": user.employee_id,
        "roles": user.roles,
        "input_mode": body.input_mode,
        "raw_input": body.message,
    }


def _scope_thread_id(user: AuthenticatedUser, raw_thread_id: str | None) -> str:
    """Bind thread IDs to the employee ID so users can never resume another employee's thread."""
    tid = (raw_thread_id or str(uuid.uuid4())).strip()
    prefix = f"{user.employee_id}:"
    return tid if tid.startswith(prefix) else f"{prefix}{tid}"


@router.post("/chat")
async def chat_sync(
    body: ChatRequest,
    request: Request,
    user: AuthenticatedUser = Depends(enforce_rate_limit),
    container=Depends(get_container),
):
    request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    thread_id = _scope_thread_id(user, body.thread_id)
    graph_input = _build_initial_input(body, user, request_id, thread_id)
    config = build_runnable_config(
        thread_id=thread_id,
        request_id=request_id,
        employee_id=user.employee_id,
        input_mode=body.input_mode,
        roles=user.roles,
    )

    if body.message:
        container.repo.save_message(
            thread_id=thread_id,
            employee_id=user.employee_id,
            role="user",
            content=body.message,
            input_mode=body.input_mode,
            origin="application",
            validated=True,
        )

    start = time.perf_counter()
    try:
        result = await container.graph.ainvoke(graph_input, config=config)
    except Exception as exc:
        logger.error("chat_sync_failed", error=str(exc), emp_hash=hash_employee_id(user.employee_id))
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Assistant failed to process your request.",
        ) from exc

    total_ms = round((time.perf_counter() - start) * 1000.0, 2)
    TOTAL_MS.observe(total_ms)

    # Check if paused at confirm_gate interrupt()
    interrupts = result.get("__interrupt__")
    if interrupts:
        draft_payload = interrupts[0].value if hasattr(interrupts[0], "value") else interrupts[0]
        return {
            "thread_id": thread_id,
            "message_id": None,
            "answer": "I've drafted a support ticket for you. Please review and click Confirm to create it.",
            "origin": "application",
            "sources": [],
            "route_trace": result.get("route_trace", []),
            "validated": True,
            "pending_action": draft_payload,
            "usage": {"total_ms": total_ms},
        }

    answer = result.get("answer_approved") or ""
    sources = result.get("citations") or []
    origin = result.get("origin") or "llm"
    msg_id = container.repo.save_message(
        thread_id=thread_id,
        employee_id=user.employee_id,
        role="assistant",
        content=answer,
        input_mode=body.input_mode,
        origin=origin,
        validated=True,
        sources=sources,
    )
    usage = dict(result.get("usage") or {})
    usage["total_ms"] = total_ms
    timings = result.get("timings") or {}
    if timings:
        usage.update(timings)

    return {
        "thread_id": thread_id,
        "message_id": msg_id,
        "answer": answer,
        "origin": origin,
        "sources": sources,
        "tool_calls": result.get("tool_calls", []),
        "route_trace": result.get("route_trace", []),
        "ticket": result.get("ticket"),
        "offer_ticket": bool(result.get("offer_ticket")),
        "validated": True,
        "usage": usage,
    }


@router.post("/chat/stream")
async def chat_stream(
    body: ChatRequest,
    request: Request,
    user: AuthenticatedUser = Depends(enforce_rate_limit),
    container=Depends(get_container),
):
    request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    thread_id = _scope_thread_id(user, body.thread_id)
    graph_input = _build_initial_input(body, user, request_id, thread_id)
    config = build_runnable_config(
        thread_id=thread_id,
        request_id=request_id,
        employee_id=user.employee_id,
        input_mode=body.input_mode,
        roles=user.roles,
    )

    if body.message:
        container.repo.save_message(
            thread_id=thread_id,
            employee_id=user.employee_id,
            role="user",
            content=body.message,
            input_mode=body.input_mode,
            origin="application",
            validated=True,
        )

    async def event_generator() -> AsyncIterator[str]:
        start = time.perf_counter()
        yield format_sse_event("meta", {"thread_id": thread_id, "request_id": request_id})

        try:
            # CRITICAL: Subscribe ONLY to 'custom' events (never raw 'messages'!)
            async for event in container.graph.astream(
                graph_input,
                config=config,
                stream_mode="custom",
            ):
                if await request.is_disconnected():
                    SSE_DISCONNECTS.inc()
                    logger.info("sse_client_disconnected", request_id=request_id)
                    return

                if not isinstance(event, dict):
                    continue
                etype = str(event.get("type", "status"))
                payload = {k: v for k, v in event.items() if k != "type"}
                yield format_sse_event(etype, payload)

            # Inspect final snapshot to detect interrupt() or persist final validated message
            snap = await container.graph.aget_state(config)
            total_ms = round((time.perf_counter() - start) * 1000.0, 2)
            TOTAL_MS.observe(total_ms)

            # Check for paused ticket confirmation interrupt
            pending_interrupts = []
            for task in getattr(snap, "tasks", ()) or ():
                for intr in getattr(task, "interrupts", ()) or ():
                    pending_interrupts.append(intr.value if hasattr(intr, "value") else intr)

            if pending_interrupts:
                draft_payload = pending_interrupts[0]
                yield format_sse_event("ticket_draft", draft_payload)
                yield format_sse_event(
                    "usage",
                    {"total_ms": total_ms, "thread_id": thread_id},
                )
                yield format_sse_event("done", {"validated": True, "interrupted": True, "thread_id": thread_id})
                return

            values = dict(getattr(snap, "values", {}) or {})
            answer = values.get("answer_approved") or ""
            sources = values.get("citations") or []
            origin = values.get("origin") or "llm"
            route_trace = values.get("route_trace") or []
            usage = dict(values.get("usage") or {})
            usage.update(values.get("timings") or {})
            usage["total_ms"] = total_ms
            usage["route_trace"] = route_trace

            msg_id = None
            if answer:
                msg_id = container.repo.save_message(
                    thread_id=thread_id,
                    employee_id=user.employee_id,
                    role="assistant",
                    content=answer,
                    input_mode=body.input_mode,
                    origin=origin,
                    validated=True,
                    sources=sources,
                )

            if values.get("ticket"):
                yield format_sse_event("ticket", values["ticket"])

            yield format_sse_event("usage", usage)
            yield format_sse_event(
                "done",
                {
                    "validated": True,
                    "interrupted": False,
                    "message_id": msg_id,
                    "thread_id": thread_id,
                    "origin": origin,
                    "retracted": bool(values.get("retracted")),
                    "offer_ticket": bool(values.get("offer_ticket")),
                    "route_trace": route_trace,
                },
            )
        except Exception as exc:
            logger.error("chat_stream_failed", request_id=request_id, error=str(exc))
            yield format_sse_event(
                "error",
                {"code": "stream_error", "message": "Unable to complete response. Please try again."},
            )
            yield format_sse_event("done", {"validated": False, "thread_id": thread_id})

    return StreamingResponse(event_generator(), media_type="text/event-stream", headers=SSE_HEADERS)
