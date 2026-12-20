"""Conditional routing functions for the LangGraph helpdesk workflow."""

from __future__ import annotations

from typing import Literal

from app.agent.state import AgentState


def route_after_input_guard(state: AgentState) -> Literal["refuse", "classify"]:
    guard = state.get("guard") or {}
    if not guard.get("allowed", False):
        return "refuse"
    return "classify"


def route_after_classify(
    state: AgentState,
) -> Literal["refuse", "rag_retrieve", "mcp_plan", "ticket_draft", "ask_ticket_details"]:
    intent = state.get("intent", "chitchat_refuse")
    domain = state.get("domain", "other")
    if domain == "other" or intent == "chitchat_refuse":
        return "refuse"
    if intent in ("policy_qa", "troubleshoot"):
        return "rag_retrieve"
    if intent in ("personal_data", "ticket_status"):
        return "mcp_plan"
    if intent == "ticket_create":
        from app.agent.policy import needs_ticket_clarification

        # If we were already awaiting details from the previous turn, draft now!
        if state.get("awaiting_ticket_details"):
            return "ticket_draft"
        if needs_ticket_clarification(state.get("clean_input") or ""):
            return "ask_ticket_details"
        return "ticket_draft"
    return "refuse"


def route_after_grade(state: AgentState) -> Literal["no_answer", "generate"]:
    return "generate" if state.get("retrieval_ok") else "no_answer"


def route_after_mcp_plan(state: AgentState) -> Literal["tool_exec", "no_answer"]:
    return "tool_exec" if state.get("pending_calls") else "no_answer"


def route_after_confirm(state: AgentState) -> Literal["ticket_create", "cancel_ack"]:
    return "ticket_create" if state.get("ticket_confirmed") else "cancel_ack"
