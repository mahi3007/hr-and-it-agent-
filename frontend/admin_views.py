"""Dedicated HR & IT Admin Portal views (separate from Employee User Portal)."""

from __future__ import annotations

import httpx
import streamlit as st

from api_client import HelpdeskAPIClient


def render_admin_portal(client: HelpdeskAPIClient, auth: dict, page: str) -> None:
    if page == "Admin Overview":
        _render_overview(client, auth)
    elif page == "User Monitoring":
        _render_users(client)
    elif page == "Ticket Inbox":
        _render_ticket_inbox(client, auth)
    elif page == "Vector DB Documents":
        _render_vector_documents(client)
    elif page == "Audit & LangSmith":
        _render_audit_and_langsmith(client)


def _render_overview(client: HelpdeskAPIClient, auth: dict) -> None:
    role_badge = "HR Admin" if "hr_admin" in auth.get("roles", []) else "IT Admin"
    st.title(f"Admin Control Center — {role_badge}")
    st.caption(
        f"Signed in as **{auth['name']}** (`{auth['employee_id']}`) · "
        "Monitor employees, manage incoming HR/IT tickets, upload policy docs to Qdrant, and monitor LangSmith."
    )

    try:
        data = client.get_admin_overview()
    except Exception as exc:
        st.error(f"Failed to load admin overview: {exc}")
        return

    stats = data.get("stats") or {}
    qdrant = data.get("qdrant") or {}
    ls = data.get("langsmith") or {}

    c1, c2, c3, c4 = st.columns(4)
    c1.markdown(
        f"<div class='enterprise-card'><div class='metric-label'>Active Employees</div>"
        f"<div class='metric-val'>{stats.get('active_users', 0)}</div></div>",
        unsafe_allow_html=True,
    )
    c2.markdown(
        f"<div class='enterprise-card'><div class='metric-label'>Open Support Tickets</div>"
        f"<div class='metric-val'>{stats.get('open_tickets', 0)}</div></div>",
        unsafe_allow_html=True,
    )
    c3.markdown(
        f"<div class='enterprise-card'><div class='metric-label'>Qdrant Vectors</div>"
        f"<div class='metric-val'>{qdrant.get('points_count', 0)}</div></div>",
        unsafe_allow_html=True,
    )
    c4.markdown(
        f"<div class='enterprise-card'><div class='metric-label'>Guard Blocks</div>"
        f"<div class='metric-val'>{stats.get('guard_blocks', 0)}</div></div>",
        unsafe_allow_html=True,
    )

    c5, c6, c7, c8 = st.columns(4)
    c5.metric("Published Policy Docs", stats.get("published_docs", 0))
    c6.metric("Quarantined Docs", stats.get("quarantined_docs", 0))
    c7.metric("MCP DB Tool Calls", stats.get("mcp_calls", 0))
    c8.metric("Pending monday.com Sync", stats.get("pending_sync_tickets", 0))

    st.divider()
    left, right = st.columns(2)
    with left:
        st.subheader("Vector Database (Qdrant)")
        st.json(qdrant)
    with right:
        st.subheader("LangSmith Observability & Engine")
        st.json(ls)
        if ls.get("enabled"):
            st.success(f"LangSmith tracing is **LIVE** → project `{ls.get('project')}`")
        else:
            st.info(
                "LangSmith tracing is in **standby**. Set `LANGSMITH_TRACING=true` and "
                "`LANGSMITH_API_KEY` in `.env` to stream live traces and run hosted evaluations."
            )


def _render_users(client: HelpdeskAPIClient) -> None:
    st.title("User Monitoring")
    st.caption("Monitor all organization employees, roles, last logins, leave consumption, and open ticket counts.")
    try:
        users = client.list_admin_users(year=2026)
        if not users:
            st.info("No users found.")
            return
        st.dataframe(
            [
                {
                    "Employee ID": u["employee_id"],
                    "Name": u["name"],
                    "Department": u["department"],
                    "Designation": u["designation"],
                    "Role": u["role"],
                    "Location": u["work_location"],
                    "Annual Remaining": u["annual_leave_remaining"],
                    "Annual Used": u["annual_leave_used"],
                    "Open Tickets": u["open_tickets"],
                    "Last Login": u.get("last_login") or "Never",
                    "Active": u["active"],
                }
                for u in users
            ],
            use_container_width=True,
            hide_index=True,
        )
    except Exception as exc:
        st.error(f"Failed to load user directory: {exc}")


def _render_ticket_inbox(client: HelpdeskAPIClient, auth: dict) -> None:
    st.title("Ticket Inbox (HR & IT)")
    st.caption("Receive, triage, and update employee support tickets submitted via the AI or Voice Assistant.")

    default_cat = "HR" if "hr_admin" in auth.get("roles", []) else "IT"
    c1, c2 = st.columns(2)
    cat_opts = ["All", "HR", "IT"]
    cat = c1.selectbox("Department Queue", cat_opts, index=cat_opts.index(default_cat))
    status_filter = c2.selectbox("Status", ["All", "open", "pending_sync", "in_progress", "resolved", "closed"])

    try:
        tickets = client.list_admin_tickets(category=cat, status=status_filter)
    except Exception as exc:
        st.error(f"Failed to load tickets: {exc}")
        return

    if not tickets:
        st.info("No tickets match the selected filters.")
        return

    for t in tickets:
        ref = t.get("monday_item_id") or t["ticket_id"]
        with st.expander(
            f"[{t['category']}] {t['summary']} — {t['employee_name']} ({t['employee_id']}) · "
            f"{t['status'].upper()} · {t['priority'].upper()}",
            expanded=t["status"] in ("open", "pending_sync"),
        ):
            st.markdown(
                f"**Ticket ID:** `{ref}`  |  **Employee:** {t['employee_name']} (`{t['employee_id']}`, {t['department']})  |  "
                f"**Email:** {t['work_email']}\n\n"
                f"**Description:** {t['description']}"
            )
            if t.get("monday_url"):
                st.markdown(f"[Open in monday.com]({t['monday_url']})")
            if t.get("sync_note"):
                st.caption(f"Sync note: {t['sync_note']}")

            uc1, uc2, uc3 = st.columns([1.4, 2.6, 1.0])
            status_choices = ["open", "in_progress", "resolved", "closed"]
            cur_idx = status_choices.index(t["status"]) if t["status"] in status_choices else 0
            new_status = uc1.selectbox("New Status", status_choices, index=cur_idx, key=f"st_{t['ticket_id']}")
            note = uc2.text_input("Admin Resolution Note", key=f"note_{t['ticket_id']}", placeholder="Optional update for audit & employee view")
            if uc3.button("Update", key=f"upd_{t['ticket_id']}", type="primary", use_container_width=True):
                try:
                    client.update_admin_ticket_status(t["ticket_id"], new_status, note)
                    st.success(f"Updated ticket `{ref}` to **{new_status}**.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Update failed: {exc}")


def _render_vector_documents(client: HelpdeskAPIClient) -> None:
    st.title("Vector Database & Document Manager")
    st.caption("Upload HR & IT policies → automated indirect-injection scan → quarantine → publish to Qdrant vector database.")

    try:
        ov = client.get_admin_overview()
        q = ov.get("qdrant") or {}
        st.info(
            f"**Qdrant Collection:** `{q.get('collection')}` · "
            f"Indexed Chunks: **{q.get('points_count', 0)}** · "
            f"Vector Dim: **{q.get('vector_size', '—')}** · "
            f"Distance: **{q.get('distance', 'COSINE')}**"
        )
    except Exception:
        pass

    with st.form("admin_upload_doc_form"):
        st.subheader("Upload New Policy Document to Vector DB")
        f = st.file_uploader("Upload PDF / DOCX / MD / TXT", type=["pdf", "docx", "md", "txt"])
        c1, c2 = st.columns(2)
        title = c1.text_input("Document Title", placeholder="e.g., Travel Reimbursement Policy")
        category = c2.selectbox("Category", ["HR", "IT"])
        c3, c4, c5 = st.columns(3)
        version = c3.text_input("Version", value="1.0")
        eff_date = c4.text_input("Effective Date (YYYY-MM-DD)", value="2026-03-01")
        audience = c5.selectbox("Audience", ["employee", "all", "hr_admin"])
        submit = st.form_submit_button("Scan & Ingest to Quarantine", type="primary")
        if submit and f and title.strip():
            try:
                res = client.ingest_document(
                    file_bytes=f.getvalue(),
                    filename=f.name,
                    content_type=f.type or "application/pdf",
                    title=title.strip(),
                    category=category,
                    version=version.strip(),
                    effective_date=eff_date.strip(),
                    audience=audience,
                )
                st.success(f"Ingested `{title}` → doc_id `{res['doc_id']}` (status={res['status']}, chunks={res['chunks']}).")
                st.rerun()
            except httpx.HTTPStatusError as exc:
                st.error(f"Ingestion rejected: {exc.response.text}")
            except Exception as exc:
                st.error(f"Ingestion failed: {exc}")

    st.divider()
    st.subheader("All Documents in Vector Store & Registry")
    try:
        docs = client.list_documents(category="All", include_all_statuses=True)
    except Exception as exc:
        st.error(f"Failed to list documents: {exc}")
        return

    if not docs:
        st.info("No documents uploaded yet.")
        return

    for d in docs:
        cols = st.columns([3.8, 1.0, 1.0])
        cols[0].markdown(
            f"**{d['title']}** (v{d['version']}) · `{d['category']}` · audience `{d['audience']}` · "
            f"**{d.get('chunk_count', 0)} chunks** · status **`{d['status']}`**"
        )
        if d["status"] == "quarantined":
            if cols[1].button("Publish", key=f"adm_pub_{d['doc_id']}", type="primary", use_container_width=True):
                try:
                    client.publish_document(d["doc_id"])
                    st.success(f"Published `{d['title']}` to Qdrant.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Publish failed: {exc}")
        if cols[2].button("Delete", key=f"adm_del_{d['doc_id']}", use_container_width=True):
            try:
                client.delete_document(d["doc_id"])
                st.success(f"Deleted `{d['title']}` and its vectors.")
                st.rerun()
            except Exception as exc:
                st.error(f"Delete failed: {exc}")


def _render_audit_and_langsmith(client: HelpdeskAPIClient) -> None:
    st.title("Security Audit Logs & LangSmith Observability")
    c1, c2 = st.columns(2)
    event_type = c1.selectbox(
        "Event Type",
        [
            "all",
            "input_guard_blocked",
            "domain_refused",
            "mcp_tool_called",
            "tool_validation_denied",
            "ticket_draft_created",
            "ticket_saved_pending_sync",
            "ticket_created_monday",
            "admin_ticket_updated",
            "document_ingested",
            "document_published",
            "document_deleted",
            "document_rejected_injection",
            "voice_transcribed",
            "login_success",
            "login_failed",
        ],
    )
    emp_filter = c2.text_input("Filter by Employee ID", placeholder="e.g., E101")

    try:
        logs = client.get_admin_audit_logs(event_type=event_type, employee_id=emp_filter, limit=200)
        if logs:
            st.dataframe(logs, use_container_width=True, hide_index=True)
        else:
            st.info("No matching audit log events.")
    except Exception as exc:
        st.error(f"Failed to load audit logs: {exc}")

    st.divider()
    st.subheader("LangSmith Agent Engineering")
    st.markdown(
        """
        - **Tracing (`LANGSMITH_TRACING=true`):** Every LangGraph node (`normalize_input`, `input_guard`, `classify_intent`, `rag_retrieve`, `mcp_plan`, `mcp_tool_exec`, `ticket_draft`, `confirm_gate`, `generate_response`) is decorated with `@traceable` and passes PII-scrubbed `RunnableConfig` metadata.
        - **Evaluation:** Run `python -m evaluation.langsmith_eval` inside `backend` to evaluate RAG grounding, routing, citations, abstention, and security blocks (logs directly to LangSmith datasets when `LANGSMITH_API_KEY` is set).
        - **LangSmith Studio / Agent Engine:** `langgraph.json` points directly to `app/agent/studio.py:graph` for visual debugging via `langgraph dev`.
        """
    )
