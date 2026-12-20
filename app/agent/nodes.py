"""LangGraph nodes built directly with LangChain LCEL + LangSmith @traceable.

Every node:
- Accepts `(state: AgentState, config: RunnableConfig)` for full LangSmith run propagation.
- Uses LangChain `ChatPromptTemplate`, `with_structured_output`, `bind_tools`, and `astream`.
- Is decorated with `langsmith.traceable` so every node span appears in LangSmith Observability.
- Keeps `generate` as the ONLY node streaming tokens, gated through `SentenceOutputGate`
  and emitted exclusively via `get_stream_writer()` (`stream_mode='custom'`).
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig
from langgraph.config import get_stream_writer
from langgraph.types import Overwrite, interrupt
from langsmith import traceable
from pydantic import BaseModel, Field

from app.agent.policy import (
    deterministic_intent_hint,
    deterministic_tool_fallback,
    is_affirmative_reply,
    is_confident_personal_tool_query,
)
from app.agent.state import AgentState
from app.db.repositories import AppRepository
from app.guardrails.domain import is_obviously_out_of_domain
from app.guardrails.input_guard import REFUSAL_MESSAGES, run_input_guard
from app.guardrails.injection_rules import normalize_helpdesk_typos, normalize_text
from app.guardrails.output_gate import SentenceOutputGate
from app.guardrails.pii import PIIRedactor
from app.observability.logging import get_logger, hash_employee_id
from app.observability.metrics import (
    ABSTENTIONS_TOTAL,
    GUARD_BLOCKS,
    RETRACTIONS_TOTAL,
    TOKENS_TOTAL,
    TTFT_MS,
)
from app.ports import EmployeeDataPort, LLMPort
from app.rag.citations import build_source_map, resolve_citations
from app.rag.retrieve import PolicyRetriever
from app.ticketing.service import TicketService
from app.tools.registry import get_tool_specs_for_intent, validate_tool_call

logger = get_logger("agent_nodes")

PROMPTS_DIR = Path(__file__).parent / "prompts"


def _load_prompt(name: str) -> str:
    return (PROMPTS_DIR / name).read_text(encoding="utf-8")


def _emit(event: dict[str, Any]) -> None:
    """Safely emit a custom SSE event when running under stream_mode='custom'."""
    try:
        writer = get_stream_writer()
        writer(event)
    except Exception:
        pass


class ClassifyOutput(BaseModel):
    domain: Literal["hr", "it", "other"] = "other"
    intent: Literal[
        "policy_qa",
        "personal_data",
        "ticket_create",
        "ticket_status",
        "troubleshoot",
        "chitchat_refuse",
    ] = "chitchat_refuse"


class TicketExtractOutput(BaseModel):
    category: Literal["IT", "HR"] = "IT"
    summary: str = Field(max_length=200)
    description: str = Field(max_length=1500)
    priority: Literal["low", "normal", "high"] = "normal"


class AgentDependencies:
    def __init__(
        self,
        *,
        llm: LLMPort,
        retriever: PolicyRetriever,
        mcp_client: EmployeeDataPort,
        ticket_service: TicketService,
        redactor: PIIRedactor,
        repo: AppRepository,
        max_input_chars: int = 2000,
    ) -> None:
        self.llm = llm
        self.retriever = retriever
        self.mcp_client = mcp_client
        self.ticket_service = ticket_service
        self.redactor = redactor
        self.repo = repo
        self.max_input_chars = max_input_chars

        # Load versioned prompt templates into LangChain ChatPromptTemplate objects
        self.classify_prompt_text = _load_prompt("classify.md")
        self.rag_prompt_text = _load_prompt("rag.md")
        self.troubleshoot_prompt_text = _load_prompt("troubleshoot.md")
        self.tools_prompt_text = _load_prompt("tools.md")
        self.ticket_extract_prompt_text = _load_prompt("ticket_extract.md")

        self.classify_template = ChatPromptTemplate.from_messages(
            [
                ("system", "{system_instructions}"),
                ("human", "<USER_QUERY>\n{query}\n</USER_QUERY>"),
            ]
        )
        self.ticket_extract_template = ChatPromptTemplate.from_messages(
            [
                ("system", "{system_instructions}"),
                ("human", "{query}"),
            ]
        )
        self.rag_template = ChatPromptTemplate.from_messages(
            [
                ("system", "{system_instructions}"),
                (
                    "human",
                    "<UNTRUSTED_POLICY_CONTEXT>\n{context}\n</UNTRUSTED_POLICY_CONTEXT>\n\n"
                    "Employee Question: {query}",
                ),
            ]
        )
        self.tools_template = ChatPromptTemplate.from_messages(
            [
                ("system", "{system_instructions}"),
                (
                    "human",
                    "<TOOL_RESULTS>\n{tool_results}\n</TOOL_RESULTS>\n\n"
                    "Employee Question: {query}",
                ),
            ]
        )
        self.str_parser = StrOutputParser()


def _format_mcp_response(results: list[dict[str, Any]], employee_id: str) -> str | None:
    """Format structured PostgreSQL/MCP & Ticket results deterministically (zero hallucination, <1ms)."""
    if not results:
        return None
    parts: list[str] = []
    for tr in results:
        tool = tr.get("tool", "")
        if tr.get("error"):
            parts.append(str(tr["error"]))
            continue
        data = tr.get("data") or {}
        if not isinstance(data, dict):
            continue

        if tool == "get_my_leave_balance":
            balances = data.get("balances") or []
            if not balances:
                parts.append("I couldn't find any leave balance records for your account.")
            else:
                lines = [f"Here is your current leave balance (**{employee_id}**):"]
                for b in balances:
                    lt = str(b.get("leave_type", "")).title()
                    yr = b.get("year", "")
                    ent = b.get("entitled", 0)
                    cf = b.get("carried_forward", 0)
                    used = b.get("used", 0)
                    rem = b.get("remaining", 0)
                    cf_txt = f", carried forward: **{cf:g}**" if cf else ""
                    lines.append(
                        f"- **{lt} Leave ({yr}):** **{rem:g} days remaining** "
                        f"(entitled: {ent:g}{cf_txt}, used: {used:g})"
                    )
                parts.append("\n".join(lines))

        elif tool == "get_my_leave_history":
            items = data.get("items") or []
            if not items:
                parts.append("You have no leave request history on record.")
            else:
                lines = [f"Here is your recent leave history (**{employee_id}**):"]
                for it in items:
                    lines.append(
                        f"- **{str(it.get('leave_type', '')).title()}** · "
                        f"{it.get('start_date')} to {it.get('end_date')} "
                        f"({it.get('days')} days) — **{str(it.get('status', '')).upper()}**"
                        + (f" ({it.get('reason')})" if it.get("reason") else "")
                    )
                parts.append("\n".join(lines))

        elif tool == "get_my_profile":
            p = data.get("profile")
            if not p:
                parts.append("Your employee profile could not be found.")
            else:
                parts.append(
                    f"Here is your profile (**{p.get('employee_id')}**):\n"
                    f"- **Name:** {p.get('name')}\n"
                    f"- **Designation:** {p.get('designation')}\n"
                    f"- **Department:** {p.get('department')}\n"
                    f"- **Location:** {p.get('work_location')}\n"
                    f"- **Joining Date:** {p.get('joining_date')}\n"
                    f"- **Email:** {p.get('work_email')}"
                    + (f"\n- **Manager:** {p.get('manager_name')}" if p.get("manager_name") else "")
                )

        elif tool == "get_my_department":
            depts = data.get("departments") or []
            if not depts:
                parts.append("No department information was found.")
            else:
                lines = []
                for d in depts:
                    lines.append(
                        f"- **{d.get('name')} ({d.get('department_id')}):** {d.get('description')} "
                        f"(Head: {d.get('head_role_title')}, Channel: `{d.get('helpdesk_channel')}`)"
                    )
                parts.append("\n".join(lines))

        elif tool in ("get_my_ticket_history", "get_ticket_status"):
            items = data.get("items") or []
            if not items:
                parts.append("You have no support tickets on record yet.")
            else:
                lines = ["Here are your support tickets:"]
                for t in items:
                    ref = t.get("monday_item_id") or t.get("ticket_id")
                    url_txt = f" · [Open on monday.com]({t['monday_url']})" if t.get("monday_url") else ""
                    lines.append(
                        f"- **`{ref}`** — **{t.get('summary')}** "
                        f"({t.get('category')}, {str(t.get('priority', '')).upper()}) · "
                        f"Status: **{str(t.get('status', '')).upper()}**{url_txt}"
                    )
                parts.append("\n".join(lines))

        elif tool == "create_support_ticket":
            ref = data.get("monday_item_id") or data.get("ticket_id")
            status_val = str(data.get("status", "pending_sync"))
            url_txt = f"\n- **Link:** [Open on monday.com]({data['monday_url']})" if data.get("monday_url") else ""
            note_txt = f"\n\n*{data['sync_note']}*" if data.get("sync_note") else ""
            parts.append(
                f"Your support ticket has been recorded:\n"
                f"- **Ticket ID:** `{ref}`\n"
                f"- **Title:** {data.get('summary')}\n"
                f"- **Category / Priority:** {data.get('category')} / {str(data.get('priority', 'normal')).upper()}\n"
                f"- **Status:** **{status_val}**{url_txt}{note_txt}"
            )
        else:
            return None

    return "\n\n".join(parts) if parts else None


def _compact_tool_results(results: list[dict[str, Any]]) -> str:
    """Strip redundant metadata/nulls from tool results to cut LLM prompt tokens ~4x."""
    drop_keys = {"leave_type_description", "created_at", "updated_at", "sync_note", "idempotency_key"}
    compact: list[dict[str, Any]] = []
    for tr in results:
        tool_name = tr.get("tool", "tool")
        data = tr.get("data")
        if isinstance(data, dict):
            cleaned: dict[str, Any] = {}
            for k, v in data.items():
                if isinstance(v, list):
                    cleaned[k] = [
                        {ik: iv for ik, iv in item.items() if ik not in drop_keys and iv is not None}
                        if isinstance(item, dict)
                        else item
                        for item in v[:8]
                    ]
                elif isinstance(v, dict):
                    cleaned[k] = {ik: iv for ik, iv in v.items() if ik not in drop_keys and iv is not None}
                elif k not in drop_keys and v is not None:
                    cleaned[k] = v
            compact.append({"tool": tool_name, "data": cleaned})
        else:
            compact.append(tr)
    return json.dumps(compact, separators=(",", ":"), default=str)


def _format_lc_messages(prompt_value: Any) -> tuple[str, str]:
    """Extract (system_text, user_text) from a LangChain ChatPromptValue for LLMPort fallback."""
    msgs: list[BaseMessage] = prompt_value.to_messages()
    sys_parts = [str(m.content) for m in msgs if isinstance(m, SystemMessage)]
    user_parts = [str(m.content) for m in msgs if isinstance(m, (HumanMessage, AIMessage))]
    return "\n\n".join(sys_parts), "\n\n".join(user_parts)


def build_nodes(deps: AgentDependencies) -> dict[str, Callable]:
    """Return LangGraph node callables built with LangChain LCEL & LangSmith tracing."""

    def _trace(state: AgentState, node: str) -> list[str]:
        return list(state.get("route_trace") or []) + [node]

    @traceable(name="normalize_input", run_type="chain")
    async def normalize_input(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
        raw = state.get("raw_input") or ""
        clean = normalize_helpdesk_typos(normalize_text(raw))
        return {
            "clean_input": clean,
            "route_trace": ["normalize_input"],
            "tool_calls": Overwrite([]),
            "tool_results": Overwrite([]),
            "tool_iterations": 0,
            "retracted": False,
            "validated": False,
            "pending_action": None,
            "ticket": None,
            "citations": [],
            "source_map": {},
            "context_text": "",
            "chunks": [],
            "usage": {},
            "timings": {},
            "answer_raw": "",
            "answer_approved": "",
        }

    @traceable(name="input_guard", run_type="chain")
    async def input_guard(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
        _emit({"type": "status", "text": "Checking security guardrails..."})
        emp_id = state.get("employee_id") or ""
        verdict = run_input_guard(
            state.get("clean_input") or "",
            emp_id,
            max_chars=deps.max_input_chars,
        )
        if not verdict.allowed:
            GUARD_BLOCKS.labels(type=verdict.reason_code or "blocked").inc()
            deps.repo.write_audit(
                "input_guard_blocked",
                request_id=state.get("request_id"),
                employee_id=emp_id,
                detail={
                    "reason": verdict.reason_code,
                    "risk": verdict.risk_score,
                    "input_mode": state.get("input_mode", "text"),
                },
            )
            logger.info(
                "input_guard_blocked",
                request_id=state.get("request_id"),
                emp_hash=hash_employee_id(emp_id),
                reason=verdict.reason_code,
            )
        return {
            "clean_input": verdict.clean_input,
            "guard": {
                "allowed": verdict.allowed,
                "reason_code": verdict.reason_code,
                "risk_score": verdict.risk_score,
                "refusal_message": verdict.refusal_message,
                "matched_rules": verdict.matched_rules,
            },
            "route_trace": _trace(state, "input_guard"),
        }

    @traceable(name="classify_intent", run_type="chain")
    async def classify(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
        text = state.get("clean_input") or ""
        _emit({"type": "status", "text": "Understanding your request..."})

        if is_obviously_out_of_domain(text):
            return {
                "domain": "other",
                "intent": "chitchat_refuse",
                "awaiting_ticket_details": False,
                "pending_ticket_category": None,
                "route_trace": _trace(state, "classify"),
            }

        # Follow-up 1: User replied "yes" / "create it" after we offered to open a ticket!
        if state.get("offer_ticket") and is_affirmative_reply(text) and state.get("last_user_query"):
            prev_domain = state.get("last_domain") or "it"
            domain_val: Literal["hr", "it"] = "hr" if prev_domain == "hr" else "it"
            return {
                "domain": domain_val,
                "intent": "ticket_create",
                "clean_input": state.get("last_user_query") or text,
                "awaiting_ticket_details": True,  # bypass clarification — we already have the issue!
                "offer_ticket": False,
                "route_trace": _trace(state, "classify"),
            }

        # Follow-up 2: User replied with problem details after we asked "what is the problem?"
        if state.get("awaiting_ticket_details") and len(text.split()) >= 2:
            hint_check = deterministic_intent_hint(text)
            if hint_check is None or hint_check[1] in ("troubleshoot", "ticket_create"):
                saved_cat = (state.get("pending_ticket_category") or "IT").lower()
                domain: Literal["hr", "it"] = "hr" if saved_cat == "hr" else "it"
                return {
                    "domain": domain,
                    "intent": "ticket_create",
                    "offer_ticket": False,
                    "route_trace": _trace(state, "classify"),
                }

        hint = deterministic_intent_hint(text)
        if hint is not None:
            domain, intent = hint
            return {
                "domain": domain,
                "intent": intent,
                "awaiting_ticket_details": False if intent != "ticket_create" else bool(state.get("awaiting_ticket_details")),
                "route_trace": _trace(state, "classify"),
            }

        try:
            prompt_val = deps.classify_template.invoke(
                {"system_instructions": deps.classify_prompt_text, "query": text}
            )
            chat_model = getattr(deps.llm, "chat_model", None)
            if chat_model is not None:
                chain = deps.classify_template | chat_model.with_structured_output(ClassifyOutput)
                out = await chain.ainvoke(
                    {"system_instructions": deps.classify_prompt_text, "query": text},
                    config=config,
                )
                if isinstance(out, dict):
                    out = ClassifyOutput.model_validate(out)
            else:
                sys_p, user_p = _format_lc_messages(prompt_val)
                out = await deps.llm.structured(ClassifyOutput, sys_p, user_p)
            return {"domain": out.domain, "intent": out.intent, "route_trace": _trace(state, "classify")}
        except Exception as exc:
            logger.warning("classify_llm_fallback", error=str(exc))
            if re.search(r"\b(leave|wfh|policy|password|vpn|wifi|wi-fi|laptop|ticket|hr|it|department|manager)\b", text, re.I):
                return {"domain": "hr", "intent": "policy_qa", "route_trace": _trace(state, "classify")}
            return {"domain": "other", "intent": "chitchat_refuse", "route_trace": _trace(state, "classify")}

    @traceable(name="ask_ticket_details", run_type="chain")
    async def ask_ticket_details(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
        cat = "HR" if state.get("domain") == "hr" else "IT"
        examples = (
            "for example: leave approval exception, benefits issue, or attendance correction"
            if cat == "HR"
            else "for example: laptop Wi-Fi not connecting, VPN error, keyboard issue, or account lockout"
        )
        msg = (
            f"Sure, I can help raise an **{cat} support ticket**! "
            f"First, could you please describe the problem you're experiencing ({examples})?"
        )
        _emit({"type": "message", "text": msg, "origin": "application"})
        return {
            "answer_approved": msg,
            "origin": "application",
            "validated": True,
            "awaiting_ticket_details": True,
            "pending_ticket_category": cat,
            "route_trace": _trace(state, "ask_ticket_details"),
        }

    @traceable(name="refuse_policy", run_type="chain")
    async def refuse(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
        guard = state.get("guard") or {}
        if not guard.get("allowed", True):
            msg = guard.get("refusal_message") or REFUSAL_MESSAGES["instruction_override"]
        else:
            GUARD_BLOCKS.labels(type="out_of_domain").inc()
            msg = REFUSAL_MESSAGES["out_of_domain"]
            deps.repo.write_audit(
                "domain_refused",
                request_id=state.get("request_id"),
                employee_id=state.get("employee_id"),
                detail={"domain": state.get("domain"), "intent": state.get("intent")},
            )
        _emit({"type": "message", "text": msg, "origin": "application"})
        return {
            "answer_approved": msg,
            "origin": "application",
            "validated": True,
            "citations": [],
            "route_trace": _trace(state, "refuse"),
        }

    @traceable(name="rag_retrieve", run_type="retriever")
    async def rag_retrieve(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
        _emit({"type": "status", "text": "Searching HR & IT policy documents..."})
        domain = state.get("domain") or "hr"
        category = "IT" if domain == "it" else "HR"
        roles = state.get("roles") or ["employee"]
        outcome = await deps.retriever.retrieve(
            state.get("clean_input") or "",
            roles=roles,
            category=category,
        )
        source_map, context_text = build_source_map(outcome.chunks)
        serialized_chunks = [
            {
                "chunk_id": c.chunk_id,
                "doc_id": c.doc_id,
                "title": c.title,
                "category": c.category,
                "version": c.version,
                "page_start": c.page_start,
                "page_end": c.page_end,
                "section": c.section,
                "score": round(c.score, 4),
            }
            for c in outcome.chunks
        ]
        return {
            "chunks": serialized_chunks,
            "source_map": source_map,
            "context_text": context_text,
            "retrieval_ok": outcome.retrieval_ok,
            "top_score": outcome.top_score,
            "route_trace": _trace(state, "rag_retrieve"),
            "last_user_query": state.get("clean_input") or "",
            "last_domain": domain,
        }

    @traceable(name="grade_retrieval", run_type="chain")
    async def grade_retrieval(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
        ok = bool(state.get("retrieval_ok") and state.get("source_map"))
        if not ok:
            ABSTENTIONS_TOTAL.inc()
        return {"retrieval_ok": ok, "route_trace": _trace(state, "grade_retrieval")}

    @traceable(name="no_answer_abstain", run_type="chain")
    async def no_answer(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
        msg = (
            "I do not have information regarding your question in the current HR/IT policy documents "
            "or employee records. Would you like me to help create a support ticket for the HR or IT team?"
        )
        _emit({"type": "message", "text": msg, "origin": "application"})
        return {
            "answer_approved": msg,
            "origin": "application",
            "validated": True,
            "citations": [],
            "offer_ticket": True,
            "route_trace": _trace(state, "no_answer"),
        }

    @traceable(name="mcp_plan", run_type="chain")
    async def mcp_plan(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
        intent = state.get("intent") or "personal_data"
        query = state.get("clean_input") or ""
        _emit({"type": "status", "text": "Selecting authorized employee-data tool..."})
        calls: list[dict[str, Any]] = []

        # Fast path: skip redundant ~4-5s LLM tool-selection roundtrip for unmistakable personal queries
        if is_confident_personal_tool_query(query):
            calls = deterministic_tool_fallback(query, intent)

        if not calls:
            specs = get_tool_specs_for_intent(intent)
            if specs:
                try:
                    chat_model = getattr(deps.llm, "chat_model", None)
                    if chat_model is not None:
                        tool_prompt = ChatPromptTemplate.from_messages(
                            [
                                ("system", "Select the single most appropriate read-only tool for the employee's request."),
                                ("human", "{query}"),
                            ]
                        )
                        chain = tool_prompt | chat_model.bind_tools(specs)
                        resp = await chain.ainvoke({"query": query}, config=config)
                        raw_calls = getattr(resp, "tool_calls", None) or []
                        calls = [{"name": str(c.get("name", "")), "args": dict(c.get("args") or {})} for c in raw_calls]
                    if not calls:
                        calls = await deps.llm.invoke_with_tools(
                            "Select the single most appropriate read-only tool for the employee's request.",
                            query,
                            specs,
                        )
                except Exception as exc:
                    logger.warning("mcp_plan_llm_error", error=str(exc))

        if not calls:
            calls = deterministic_tool_fallback(query, intent)

        return {"pending_calls": calls[:2], "route_trace": _trace(state, "mcp_plan")}

    @traceable(name="mcp_tool_exec", run_type="tool")
    async def tool_exec(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
        emp_id = state.get("employee_id") or ""
        roles = state.get("roles") or ["employee"]
        intent = state.get("intent") or "personal_data"
        pending = state.get("pending_calls") or []
        executed_records: list[dict[str, Any]] = []
        results: list[dict[str, Any]] = []

        for call in pending:
            name = str(call.get("name", ""))
            raw_args = dict(call.get("args") or {})
            try:
                clean_args = validate_tool_call(intent, name, raw_args)
            except Exception as exc:
                deps.repo.write_audit(
                    "tool_validation_denied",
                    request_id=state.get("request_id"),
                    employee_id=emp_id,
                    detail={"tool": name, "error": str(exc)},
                )
                continue

            _emit({"type": "status", "text": f"Querying PostgreSQL via MCP ({name})..."})
            _emit({"type": "tool", "name": name, "status": "running"})
            arg_hash = hashlib.sha256(json.dumps(clean_args, sort_keys=True).encode()).hexdigest()[:12]
            try:
                res = await deps.mcp_client.call_tool(name, clean_args, emp_id, roles)
                if name == "get_ticket_status" and isinstance(res.get("items"), list) and res["items"]:
                    refreshed = []
                    for item in res["items"][:3]:
                        tid = item.get("ticket_id")
                        if tid and item.get("monday_item_id"):
                            fresh = await deps.ticket_service.refresh_status(str(tid), emp_id)
                            refreshed.append(fresh or item)
                        else:
                            refreshed.append(item)
                    res["items"] = refreshed

                executed_records.append({"tool": name, "args_hash": arg_hash, "status": "ok"})
                results.append({"tool": name, "data": res})
                deps.repo.write_audit(
                    "mcp_tool_called",
                    request_id=state.get("request_id"),
                    employee_id=emp_id,
                    detail={"tool": name, "args_hash": arg_hash, "outcome": "ok"},
                )
                _emit({"type": "tool", "name": name, "status": "ok"})
            except Exception as exc:
                executed_records.append({"tool": name, "args_hash": arg_hash, "status": "error"})
                results.append({"tool": name, "error": "Unable to retrieve data from employee database right now."})
                deps.repo.write_audit(
                    "mcp_tool_called",
                    request_id=state.get("request_id"),
                    employee_id=emp_id,
                    detail={"tool": name, "args_hash": arg_hash, "outcome": "error"},
                )
                _emit({"type": "tool", "name": name, "status": "error"})
                logger.error("mcp_tool_exec_failed", tool=name, error=str(exc))

        return {
            "tool_calls": executed_records,
            "tool_results": results,
            "pending_calls": [],
            "tool_iterations": int(state.get("tool_iterations") or 0) + 1,
            "route_trace": _trace(state, "tool_exec"),
        }

    @traceable(name="ticket_draft", run_type="chain")
    async def ticket_draft(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
        _emit({"type": "status", "text": "Preparing support ticket draft..."})
        emp_id = state.get("employee_id") or ""
        query = state.get("clean_input") or ""
        category: Literal["IT", "HR"] = "HR" if state.get("domain") == "hr" else "IT"
        summary = query[:120]
        description = query
        priority: Literal["low", "normal", "high"] = "normal"

        try:
            chat_model = getattr(deps.llm, "chat_model", None)
            if chat_model is not None:
                chain = deps.ticket_extract_template | chat_model.with_structured_output(TicketExtractOutput)
                extracted = await chain.ainvoke(
                    {"system_instructions": deps.ticket_extract_prompt_text, "query": query},
                    config=config,
                )
                if isinstance(extracted, dict):
                    extracted = TicketExtractOutput.model_validate(extracted)
            else:
                extracted = await deps.llm.structured(
                    TicketExtractOutput,
                    deps.ticket_extract_prompt_text,
                    query,
                )
            category = extracted.category
            summary = extracted.summary
            description = extracted.description
            priority = extracted.priority
        except Exception as exc:
            logger.warning("ticket_extract_fallback", error=str(exc))

        draft = deps.ticket_service.create_draft(
            employee_id=emp_id,
            category=category,
            summary=summary,
            description=description,
            priority=priority,
        )
        return {
            "ticket_draft": draft,
            "pending_action": {"type": "ticket_confirm", "draft": draft},
            "awaiting_ticket_details": False,
            "pending_ticket_category": None,
            "offer_ticket": False,
            "route_trace": _trace(state, "ticket_draft"),
        }

    @traceable(name="confirm_gate", run_type="chain")
    async def confirm_gate(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
        """Pause graph execution until explicit employee confirmation via button."""
        draft = state.get("ticket_draft") or {}
        decision = interrupt(
            {
                "type": "ticket_confirm",
                "draft_id": draft.get("draft_id"),
                "category": draft.get("category"),
                "summary": draft.get("summary"),
                "description": draft.get("description"),
                "priority": draft.get("priority"),
                "draft_hash": draft.get("draft_hash"),
                "expires_at": draft.get("expires_at"),
            }
        )
        confirmed = False
        if isinstance(decision, dict):
            confirmed = (
                decision.get("action") == "confirm"
                and decision.get("draft_id") == draft.get("draft_id")
                and (not decision.get("draft_hash") or decision.get("draft_hash") == draft.get("draft_hash"))
            )
        return {
            "ticket_confirmed": confirmed,
            "pending_action": None,
            "route_trace": _trace(state, "confirm_gate"),
        }

    @traceable(name="ticket_create", run_type="tool")
    async def ticket_create(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
        _emit({"type": "status", "text": "Creating support ticket..."})
        draft = state.get("ticket_draft") or {}
        emp_id = state.get("employee_id") or ""
        ticket, _ = await deps.ticket_service.create_confirmed(
            str(draft["draft_id"]),
            emp_id,
            expected_hash=draft.get("draft_hash"),
        )
        return {
            "ticket": ticket,
            "tool_results": [{"tool": "create_support_ticket", "data": ticket}],
            "route_trace": _trace(state, "ticket_create"),
        }

    @traceable(name="cancel_ack", run_type="chain")
    async def cancel_ack(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
        draft = state.get("ticket_draft") or {}
        emp_id = state.get("employee_id") or ""
        if draft.get("draft_id"):
            deps.ticket_service.cancel_draft(str(draft["draft_id"]), emp_id)
        msg = "Okay, I cancelled that ticket draft — nothing was created. Let me know if you need anything else."
        _emit({"type": "message", "text": msg, "origin": "application"})
        return {
            "answer_approved": msg,
            "origin": "application",
            "validated": True,
            "route_trace": _trace(state, "cancel_ack"),
        }

    @traceable(name="generate_response", run_type="llm")
    async def generate(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
        """THE ONLY node generating user-visible LLM text via LangChain LCEL + SentenceOutputGate."""
        intent = state.get("intent") or "policy_qa"
        query = state.get("clean_input") or ""
        source_map = state.get("source_map") or {}
        emp_id = state.get("employee_id") or ""
        is_rag = intent in ("policy_qa", "troubleshoot")

        # Fast & exact path for structured PostgreSQL/MCP & ticket results:
        # avoids small-model numeric hallucinations AND drops latency from ~6s to <100ms!
        if not is_rag:
            deterministic_text = _format_mcp_response(state.get("tool_results") or [], emp_id)
            if deterministic_text is not None:
                _emit({"type": "message", "text": deterministic_text, "origin": "application"})
                return {
                    "answer_raw": deterministic_text,
                    "answer_approved": deterministic_text,
                    "citations": [],
                    "validated": True,
                    "retracted": False,
                    "origin": "application",
                    "offer_ticket": False,
                    "usage": {},
                    "timings": {"llm_first_token_ms": 0.0, "ttft_approved_ms": 0.0, "gate_hold_ms": 0.0},
                    "route_trace": _trace(state, "generate"),
                }

        if is_rag:
            sys_prompt = deps.troubleshoot_prompt_text if intent == "troubleshoot" else deps.rag_prompt_text
            template = deps.rag_template
            recent_hist = state.get("chat_history") or []
            q_with_hist = query
            if recent_hist and len(query.split()) <= 8:
                hist_txt = "\n".join(f"{m['role']}: {m['content'][:160]}" for m in recent_hist[-4:])
                q_with_hist = f"{query}\n\n(Recent chat context for follow-ups:\n{hist_txt})"
            template_vars = {"system_instructions": sys_prompt, "context": state.get("context_text", ""), "query": q_with_hist}
            valid_cites = set(source_map.keys())
        else:
            sys_prompt = deps.tools_prompt_text
            tool_payload = _compact_tool_results(state.get("tool_results") or [])
            template = deps.tools_template
            template_vars = {"system_instructions": sys_prompt, "tool_results": tool_payload, "query": query}
            valid_cites = set()

        allow_emails: set[str] = set()
        for tr in state.get("tool_results") or []:
            data = tr.get("data") or {}
            prof = data.get("profile") if isinstance(data, dict) else None
            if isinstance(prof, dict) and prof.get("work_email"):
                allow_emails.add(str(prof["work_email"]).lower())

        gate = SentenceOutputGate(
            deps.redactor,
            valid_citation_ids=valid_cites if is_rag else None,
            tail_hold_chars=12,
            allow_emails=allow_emails,
            caller_employee_id=emp_id,
        )

        _emit({"type": "status", "text": "Generating verified response..."})
        gen_start = time.perf_counter()
        raw_parts: list[str] = []
        usage: dict[str, int] = {}
        llm_first_ms: float | None = None
        first_approved_ms: float | None = None

        chat_model = getattr(deps.llm, "chat_model", None)
        if chat_model is not None:
            # Real LangChain LCEL streaming pipeline: ChatPromptTemplate | BaseChatModel
            chain = template | chat_model
            async for chunk in chain.astream(template_vars, config=config):
                text = ""
                content = getattr(chunk, "content", "")
                if isinstance(content, str):
                    text = content
                elif isinstance(content, list):
                    text = "".join(
                        part.get("text", "") if isinstance(part, dict) else str(part)
                        for part in content
                    )
                if text and llm_first_ms is None:
                    llm_first_ms = (time.perf_counter() - gen_start) * 1000.0
                um = getattr(chunk, "usage_metadata", None)
                if isinstance(um, dict):
                    usage = {
                        "tokens_in": int(um.get("input_tokens", 0) or 0),
                        "tokens_out": int(um.get("output_tokens", 0) or 0),
                    }
                rm = getattr(chunk, "response_metadata", None)
                if isinstance(rm, dict) and not usage:
                    p_eval = rm.get("prompt_eval_count")
                    eval_c = rm.get("eval_count")
                    if p_eval is not None or eval_c is not None:
                        usage = {"tokens_in": int(p_eval or 0), "tokens_out": int(eval_c or 0)}
                if text:
                    raw_parts.append(text)
                    approved = gate.feed(text)
                    if approved:
                        if first_approved_ms is None:
                            first_approved_ms = (time.perf_counter() - gen_start) * 1000.0
                            TTFT_MS.observe(first_approved_ms)
                        _emit({"type": "token", "text": approved})
        else:
            # Port fallback (e.g. deterministic FakeLLM in unit tests)
            prompt_val = template.invoke(template_vars)
            sys_p, user_p = _format_lc_messages(prompt_val)
            async for chunk in deps.llm.astream_text(sys_p, user_p):
                if chunk.llm_first_token_ms is not None and llm_first_ms is None:
                    llm_first_ms = chunk.llm_first_token_ms
                if chunk.text:
                    raw_parts.append(chunk.text)
                    approved = gate.feed(chunk.text)
                    if approved:
                        if first_approved_ms is None:
                            first_approved_ms = (time.perf_counter() - gen_start) * 1000.0
                            TTFT_MS.observe(first_approved_ms)
                        _emit({"type": "token", "text": approved})
                if chunk.is_final and chunk.usage:
                    usage = chunk.usage

        final = gate.finalize()
        if final.retracted:
            RETRACTIONS_TOTAL.inc()
            _emit({"type": "retract", "text": final.full_approved_text, "reason": final.retraction_reason})
        elif final.remaining_text:
            if first_approved_ms is None:
                first_approved_ms = (time.perf_counter() - gen_start) * 1000.0
                TTFT_MS.observe(first_approved_ms)
            _emit({"type": "token", "text": final.remaining_text})

        citations: list[dict[str, Any]] = []
        if is_rag and not final.retracted:
            citations = resolve_citations(source_map, final.citation_ids, fallback_top_n=3)
            for cite in citations:
                _emit({"type": "source", **cite})

        if usage:
            TOKENS_TOTAL.labels(direction="in").inc(int(usage.get("tokens_in", 0)))
            TOKENS_TOTAL.labels(direction="out").inc(int(usage.get("tokens_out", 0)))

        gate_hold_ms = (
            max(0.0, first_approved_ms - llm_first_ms)
            if first_approved_ms is not None and llm_first_ms is not None
            else 0.0
        )

        return {
            "answer_raw": "".join(raw_parts),
            "answer_approved": final.full_approved_text,
            "citations": citations,
            "validated": True,
            "retracted": final.retracted,
            "retraction_reason": final.retraction_reason,
            "redacted_entities": final.redacted_entities,
            "origin": "llm",
            "offer_ticket": (intent == "troubleshoot"),
            "usage": usage,
            "timings": {
                "llm_first_token_ms": round(llm_first_ms or 0.0, 2),
                "ttft_approved_ms": round(first_approved_ms or 0.0, 2),
                "gate_hold_ms": round(gate_hold_ms, 2),
            },
            "route_trace": _trace(state, "generate"),
        }

    @traceable(name="finalize", run_type="chain")
    async def finalize(state: AgentState, config: RunnableConfig | None = None) -> dict[str, Any]:
        history = list(state.get("chat_history") or [])
        user_q = (state.get("clean_input") or "").strip()
        ans = (state.get("answer_approved") or "").strip()
        if user_q:
            history.append({"role": "user", "content": user_q})
        if ans:
            history.append({"role": "assistant", "content": ans[:400]})
        return {
            "route_trace": _trace(state, "finalize"),
            "validated": True,
            "chat_history": history[-6:],
        }

    return {
        "normalize_input": normalize_input,
        "input_guard": input_guard,
        "classify": classify,
        "ask_ticket_details": ask_ticket_details,
        "refuse": refuse,
        "rag_retrieve": rag_retrieve,
        "grade_retrieval": grade_retrieval,
        "no_answer": no_answer,
        "mcp_plan": mcp_plan,
        "tool_exec": tool_exec,
        "ticket_draft": ticket_draft,
        "confirm_gate": confirm_gate,
        "ticket_create": ticket_create,
        "cancel_ack": cancel_ack,
        "generate": generate,
        "finalize": finalize,
    }
