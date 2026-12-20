"""StateGraph assembly for the HR & IT Helpdesk Agent."""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agent.nodes import AgentDependencies, build_nodes
from app.agent.routing import (
    route_after_classify,
    route_after_confirm,
    route_after_grade,
    route_after_input_guard,
    route_after_mcp_plan,
)
from app.agent.state import AgentState


def build_helpdesk_graph(deps: AgentDependencies, checkpointer: Any = None):
    """Compile the single controlled LangGraph helpdesk workflow."""
    nodes = build_nodes(deps)
    builder = StateGraph(AgentState)

    for name, fn in nodes.items():
        builder.add_node(name, fn)

    builder.add_edge(START, "normalize_input")
    builder.add_edge("normalize_input", "input_guard")
    builder.add_conditional_edges(
        "input_guard",
        route_after_input_guard,
        ["refuse", "classify"],
    )
    builder.add_conditional_edges(
        "classify",
        route_after_classify,
        ["refuse", "rag_retrieve", "mcp_plan", "ticket_draft", "ask_ticket_details"],
    )

    # RAG / Troubleshoot path
    builder.add_edge("rag_retrieve", "grade_retrieval")
    builder.add_conditional_edges(
        "grade_retrieval",
        route_after_grade,
        ["no_answer", "generate"],
    )

    # MCP / Postgres path
    builder.add_conditional_edges(
        "mcp_plan",
        route_after_mcp_plan,
        ["tool_exec", "no_answer"],
    )
    builder.add_edge("tool_exec", "generate")

    # Ticket creation path (explicit HITL confirmation via interrupt())
    builder.add_edge("ticket_draft", "confirm_gate")
    builder.add_conditional_edges(
        "confirm_gate",
        route_after_confirm,
        ["ticket_create", "cancel_ack"],
    )
    builder.add_edge("ticket_create", "generate")

    # Converge to finalize -> END
    builder.add_edge("ask_ticket_details", "finalize")
    builder.add_edge("refuse", "finalize")
    builder.add_edge("no_answer", "finalize")
    builder.add_edge("cancel_ack", "finalize")
    builder.add_edge("generate", "finalize")
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=checkpointer)
