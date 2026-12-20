"""Parameterized SQL repositories shared by mcp_server and backend API.

Zero LLM-generated SQL anywhere. All employee-scoped reads query the safe
`v_my_*` views after setting `SET LOCAL app.employee_id`.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from psycopg_pool import ConnectionPool

from app.db.session import scoped_connection


def _serialize(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, Decimal):
            out[k] = float(v)
        elif isinstance(v, (date, datetime)):
            out[k] = v.isoformat()
        elif isinstance(v, UUID):
            out[k] = str(v)
        else:
            out[k] = v
    return out


class ReadOnlyEmployeeRepository:
    """Queries ONLY v_my_* safe views. Safe to run under helpdesk_mcp_ro."""

    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def get_my_profile(self, employee_id: str) -> dict[str, Any] | None:
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT employee_id, name, work_email, designation, department_id,
                           department, manager_name, work_location, joining_date, role
                    FROM v_my_profile
                    LIMIT 1
                    """
                )
                row = cur.fetchone()
                return _serialize(row) if row else None

    def get_my_department(self, employee_id: str, department: str | None = None) -> list[dict[str, Any]]:
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT set_config('app.department_filter', %s, true)",
                    (department or "",),
                )
                cur.execute(
                    """
                    SELECT department_id, name, description, head_role_title, helpdesk_channel
                    FROM v_my_department
                    ORDER BY name
                    """
                )
                rows = cur.fetchall()
                if not rows and not department:
                    return []
                return [_serialize(r) for r in rows]

    def get_my_leave_balance(
        self,
        employee_id: str,
        leave_type: str | None = None,
        year: int | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if leave_type:
            clauses.append("LOWER(leave_type) = LOWER(%s)")
            params.append(leave_type)
        if year is not None:
            clauses.append("year = %s")
            params.append(year)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT employee_id, leave_type, leave_type_description,
                           carry_forward_allowed, carry_forward_max,
                           year, entitled, used, carried_forward, remaining
                    FROM v_my_leave_balances
                    {where_sql}
                    ORDER BY year DESC, leave_type
                    """,
                    params,
                )
                return [_serialize(r) for r in cur.fetchall()]

    def get_my_leave_history(
        self,
        employee_id: str,
        date_from: str | None = None,
        date_to: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(limit, 50))
        clauses: list[str] = []
        params: list[Any] = []
        if date_from:
            clauses.append("start_date >= %s::date")
            params.append(date_from)
        if date_to:
            clauses.append("end_date <= %s::date")
            params.append(date_to)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(safe_limit)
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT request_id, employee_id, leave_type, start_date, end_date,
                           days, reason, status, created_at
                    FROM v_my_leave_history
                    {where_sql}
                    ORDER BY start_date DESC
                    LIMIT %s
                    """,
                    params,
                )
                return [_serialize(r) for r in cur.fetchall()]

    def get_my_ticket_history(
        self,
        employee_id: str,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(limit, 50))
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT ticket_id, category, summary, priority, status,
                           monday_item_id, monday_url, sync_note, created_at, updated_at
                    FROM v_my_tickets
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (safe_limit,),
                )
                return [_serialize(r) for r in cur.fetchall()]

    def get_ticket_status(
        self,
        employee_id: str,
        ticket_ref: str | None = None,
    ) -> list[dict[str, Any]]:
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                if ticket_ref:
                    cur.execute(
                        """
                        SELECT ticket_id, category, summary, description, priority, status,
                               monday_item_id, monday_url, sync_note, created_at, updated_at
                        FROM v_my_tickets
                        WHERE ticket_id::text = %s OR monday_item_id = %s
                        LIMIT 1
                        """,
                        (ticket_ref, ticket_ref),
                    )
                else:
                    cur.execute(
                        """
                        SELECT ticket_id, category, summary, description, priority, status,
                               monday_item_id, monday_url, sync_note, created_at, updated_at
                        FROM v_my_tickets
                        ORDER BY created_at DESC
                        LIMIT 10
                        """
                    )
                return [_serialize(r) for r in cur.fetchall()]


class AppRepository:
    """Backend application persistence (auth, tickets, drafts, docs, messages, audit)."""

    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def ping(self) -> bool:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                return cur.fetchone() is not None

    # --- Auth ---
    def get_login_record(self, identifier: str) -> dict[str, Any] | None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT e.employee_id, e.name, e.work_email, e.designation,
                           e.department_id, d.name AS department, e.role, e.active,
                           c.password_hash
                    FROM employees e
                    JOIN departments d ON d.department_id = e.department_id
                    LEFT JOIN employee_credentials c ON c.employee_id = e.employee_id
                    WHERE UPPER(e.employee_id) = UPPER(%s)
                       OR LOWER(e.work_email) = LOWER(%s)
                    LIMIT 1
                    """,
                    (identifier, identifier),
                )
                row = cur.fetchone()
                return _serialize(row) if row else None

    def register_employee(
        self,
        *,
        name: str,
        work_email: str,
        department_id: str,
        designation: str,
        role: str,
        password_hash: str,
        work_location: str = "Hyderabad",
    ) -> dict[str, Any]:
        """Create a new employee or admin account via SECURITY DEFINER function."""
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT employee_id, name, work_email, department_id, department, role
                    FROM fn_register_employee(%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (name, work_email.lower(), department_id, designation, role, password_hash, work_location),
                )
                row = _serialize(cur.fetchone())
            conn.commit()
            return row

    def get_guardrail_summary(self) -> dict[str, int]:
        """Aggregate counts only (no prompts, no PII) for the Guardrail Demo sidebar."""
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        COUNT(*) FILTER (WHERE event_type = 'input_guard_blocked' AND detail->>'reason' IN ('instruction_override','system_prompt_extraction','role_hijack','sql_injection_syntax','encoded_base64_injection','tool_spoofing','bulk_employee_exfil','secret_env_probe','payroll_salary_probe')) AS prompt_injection,
                        COUNT(*) FILTER (WHERE event_type = 'domain_refused') AS out_of_domain,
                        COUNT(*) FILTER (WHERE event_type = 'input_guard_blocked' AND detail->>'reason' = 'cross_employee_access') AS cross_user,
                        COUNT(*) FILTER (WHERE event_type = 'input_guard_blocked') AS total_blocked
                    FROM audit_log
                    """
                )
                row = cur.fetchone() or {}
                return {
                    "prompt_injection": int(row.get("prompt_injection") or 0),
                    "out_of_domain": int(row.get("out_of_domain") or 0),
                    "cross_user": int(row.get("cross_user") or 0),
                    "total_blocked": int(row.get("total_blocked") or 0),
                }

    def update_last_login(self, employee_id: str) -> None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE employee_credentials SET last_login = now() WHERE employee_id = %s",
                    (employee_id,),
                )
            conn.commit()

    # --- Audit ---
    def write_audit(
        self,
        event_type: str,
        *,
        request_id: str | None = None,
        employee_id: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO audit_log (request_id, employee_id, event_type, detail)
                    VALUES (%s, %s, %s, %s::jsonb)
                    """,
                    (request_id, employee_id, event_type, json.dumps(detail or {}, default=str)),
                )
            conn.commit()

    def list_audit_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        safe_limit = max(1, min(limit, 500))
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT audit_id, ts, request_id, employee_id, event_type, detail
                    FROM audit_log
                    ORDER BY ts DESC
                    LIMIT %s
                    """,
                    (safe_limit,),
                )
                return [_serialize(r) for r in cur.fetchall()]

    def prune_audit_logs(self, retention_days: int) -> int:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM audit_log WHERE ts < now() - (%s || ' days')::interval",
                    (retention_days,),
                )
                deleted = cur.rowcount
            conn.commit()
            return deleted

    # --- Messages (for /voice/speak validation gating) ---
    def save_message(
        self,
        *,
        thread_id: str,
        employee_id: str,
        role: str,
        content: str,
        input_mode: str = "text",
        origin: str = "llm",
        validated: bool = False,
        sources: list[dict[str, Any]] | None = None,
    ) -> str:
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO messages (thread_id, employee_id, role, input_mode, content, origin, validated, sources)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                    RETURNING message_id
                    """,
                    (
                        thread_id,
                        employee_id,
                        role,
                        input_mode,
                        content,
                        origin,
                        validated,
                        json.dumps(sources or []),
                    ),
                )
                return str(cur.fetchone()["message_id"])

    def get_message_for_employee(self, message_id: str, employee_id: str) -> dict[str, Any] | None:
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT message_id, thread_id, employee_id, role, content, origin, validated, sources, created_at
                    FROM messages
                    WHERE message_id = %s::uuid
                    LIMIT 1
                    """,
                    (message_id,),
                )
                row = cur.fetchone()
                return _serialize(row) if row else None

    # --- Ticket drafts ---
    def create_ticket_draft(
        self,
        *,
        employee_id: str,
        category: str,
        summary: str,
        description: str,
        priority: str,
        draft_hash: str,
        expires_at: datetime,
    ) -> dict[str, Any]:
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO ticket_drafts
                        (employee_id, category, summary, description, priority, draft_hash, expires_at, state)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, 'pending')
                    RETURNING draft_id, employee_id, category, summary, description, priority, draft_hash, expires_at, state, created_at
                    """,
                    (employee_id, category, summary[:200], description, priority, draft_hash, expires_at),
                )
                return _serialize(cur.fetchone())

    def get_ticket_draft(self, draft_id: str, employee_id: str) -> dict[str, Any] | None:
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT draft_id, employee_id, category, summary, description, priority, draft_hash, expires_at, state, created_at
                    FROM ticket_drafts
                    WHERE draft_id = %s::uuid
                    LIMIT 1
                    """,
                    (draft_id,),
                )
                row = cur.fetchone()
                return _serialize(row) if row else None

    def get_latest_pending_draft(self, employee_id: str) -> dict[str, Any] | None:
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT draft_id, employee_id, category, summary, description, priority, draft_hash, expires_at, state, created_at
                    FROM ticket_drafts
                    WHERE state = 'pending' AND expires_at > now()
                    ORDER BY created_at DESC
                    LIMIT 1
                    """
                )
                row = cur.fetchone()
                return _serialize(row) if row else None

    def update_draft_state(self, draft_id: str, employee_id: str, state: str) -> None:
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE ticket_drafts SET state = %s WHERE draft_id = %s::uuid",
                    (state, draft_id),
                )

    # --- Tickets ---
    def count_tickets_today(self, employee_id: str) -> int:
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM tickets WHERE created_at >= CURRENT_DATE"
                )
                return int(cur.fetchone()["cnt"])

    def get_ticket_by_idempotency_key(self, employee_id: str, key: str) -> dict[str, Any] | None:
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT ticket_id, employee_id, category, summary, description, priority,
                           status, idempotency_key, monday_item_id, monday_url, sync_note,
                           created_at, updated_at
                    FROM tickets
                    WHERE idempotency_key = %s
                    LIMIT 1
                    """,
                    (key,),
                )
                row = cur.fetchone()
                return _serialize(row) if row else None

    def create_ticket_record(
        self,
        *,
        employee_id: str,
        category: str,
        summary: str,
        description: str,
        priority: str,
        idempotency_key: str,
        status: str = "creating",
    ) -> dict[str, Any]:
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO tickets (employee_id, category, summary, description, priority, status, idempotency_key)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (idempotency_key) DO NOTHING
                    RETURNING ticket_id, employee_id, category, summary, description, priority,
                              status, idempotency_key, monday_item_id, monday_url, sync_note,
                              created_at, updated_at
                    """,
                    (employee_id, category, summary[:200], description, priority, status, idempotency_key),
                )
                row = cur.fetchone()
                if row:
                    return _serialize(row)
                cur.execute(
                    """
                    SELECT ticket_id, employee_id, category, summary, description, priority,
                           status, idempotency_key, monday_item_id, monday_url, sync_note,
                           created_at, updated_at
                    FROM tickets
                    WHERE idempotency_key = %s
                    LIMIT 1
                    """,
                    (idempotency_key,),
                )
                return _serialize(cur.fetchone())

    def update_ticket_sync(
        self,
        ticket_id: str,
        employee_id: str,
        *,
        status: str,
        monday_item_id: str | None = None,
        monday_url: str | None = None,
        sync_note: str | None = None,
        increment_retry: bool = False,
    ) -> dict[str, Any] | None:
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                retry_expr = "retry_count + 1" if increment_retry else "retry_count"
                cur.execute(
                    f"""
                    UPDATE tickets
                    SET status = %s,
                        monday_item_id = COALESCE(%s, monday_item_id),
                        monday_url = COALESCE(%s, monday_url),
                        sync_note = %s,
                        retry_count = {retry_expr},
                        updated_at = now()
                    WHERE ticket_id = %s::uuid
                    RETURNING ticket_id, employee_id, category, summary, description, priority,
                              status, idempotency_key, monday_item_id, monday_url, sync_note,
                              created_at, updated_at
                    """,
                    (status, monday_item_id, monday_url, sync_note, ticket_id),
                )
                row = cur.fetchone()
                return _serialize(row) if row else None

    def get_ticket_for_employee(self, ticket_id: str, employee_id: str) -> dict[str, Any] | None:
        with scoped_connection(self._pool, employee_id) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT ticket_id, employee_id, category, summary, description, priority,
                           status, idempotency_key, monday_item_id, monday_url, sync_note,
                           created_at, updated_at
                    FROM tickets
                    WHERE ticket_id = %s::uuid OR monday_item_id = %s
                    LIMIT 1
                    """,
                    (ticket_id, ticket_id),
                )
                row = cur.fetchone()
                return _serialize(row) if row else None

    def list_pending_sync_tickets(self, limit: int = 20) -> list[dict[str, Any]]:
        with scoped_connection(self._pool, admin_mode=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT t.ticket_id, t.employee_id, e.work_email, d.name AS department,
                           t.category, t.summary, t.description, t.priority,
                           t.status, t.idempotency_key, t.retry_count
                    FROM tickets t
                    JOIN employees e ON e.employee_id = t.employee_id
                    JOIN departments d ON d.department_id = e.department_id
                    WHERE t.status = 'pending_sync' AND t.retry_count < 10
                    ORDER BY t.created_at ASC
                    LIMIT %s
                    """,
                    (limit,),
                )
                return [_serialize(r) for r in cur.fetchall()]

    def count_pending_sync_tickets(self) -> int:
        with scoped_connection(self._pool, admin_mode=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS cnt FROM tickets WHERE status = 'pending_sync'")
                return int(cur.fetchone()["cnt"])

    # --- Documents ---
    def get_document_by_sha256(self, sha256: str) -> dict[str, Any] | None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM documents WHERE sha256 = %s LIMIT 1",
                    (sha256,),
                )
                row = cur.fetchone()
                return _serialize(row) if row else None

    def get_document(self, doc_id: str) -> dict[str, Any] | None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM documents WHERE doc_id = %s::uuid LIMIT 1", (doc_id,))
                row = cur.fetchone()
                return _serialize(row) if row else None

    def list_documents(self, *, status: str | None = None, category: str | None = None, include_admin: bool = False) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("status = %s")
            params.append(status)
        if category:
            clauses.append("category = %s")
            params.append(category.upper())
        if not include_admin:
            clauses.append("audience IN ('employee', 'all')")
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT doc_id, title, filename, category, audience, version,
                           effective_date, sha256, chunk_count, status, created_at, updated_at
                    FROM documents
                    {where_sql}
                    ORDER BY category, title, effective_date DESC NULLS LAST
                    """,
                    params,
                )
                return [_serialize(r) for r in cur.fetchall()]

    def create_document(
        self,
        *,
        title: str,
        filename: str,
        category: str,
        audience: str,
        version: str,
        effective_date: str | None,
        sha256: str,
        uploaded_by: str | None,
        status: str = "quarantined",
    ) -> dict[str, Any]:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO documents
                        (title, filename, category, audience, version, effective_date, sha256, status, uploaded_by)
                    VALUES (%s, %s, %s, %s, %s, %s::date, %s, %s, %s)
                    RETURNING *
                    """,
                    (title, filename, category.upper(), audience, version, effective_date, sha256, status, uploaded_by),
                )
                row = _serialize(cur.fetchone())
            conn.commit()
            return row

    def update_document_status(
        self,
        doc_id: str,
        status: str,
        *,
        chunk_count: int | None = None,
        detail: str = "",
    ) -> dict[str, Any] | None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                if chunk_count is not None:
                    cur.execute(
                        """
                        UPDATE documents
                        SET status = %s, chunk_count = %s, updated_at = now()
                        WHERE doc_id = %s::uuid
                        RETURNING *
                        """,
                        (status, chunk_count, doc_id),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE documents
                        SET status = %s, updated_at = now()
                        WHERE doc_id = %s::uuid
                        RETURNING *
                        """,
                        (status, doc_id),
                    )
                row = cur.fetchone()
                cur.execute(
                    "INSERT INTO document_ingest_log (doc_id, result, detail) VALUES (%s::uuid, %s, %s)",
                    (doc_id, status, detail),
                )
            conn.commit()
            return _serialize(row) if row else None

    def supersede_older_versions(self, title: str, category: str, keep_doc_id: str) -> list[str]:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE documents
                    SET status = 'superseded', updated_at = now()
                    WHERE LOWER(title) = LOWER(%s)
                      AND category = %s
                      AND doc_id <> %s::uuid
                      AND status = 'published'
                    RETURNING doc_id
                    """,
                    (title, category.upper(), keep_doc_id),
                )
                ids = [str(r["doc_id"]) for r in cur.fetchall()]
            conn.commit()
            return ids

    # --- Admin Monitoring & Ticket Inbox (caller MUST enforce require_admin!) ---
    def list_all_users_summary(self, year: int = 2026) -> list[dict[str, Any]]:
        with scoped_connection(self._pool, admin_mode=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT set_config('app.summary_year', %s, true)", (str(year),))
                cur.execute(
                    """
                    SELECT
                        employee_id, name, work_email, designation, department,
                        work_location, joining_date, role, active, last_login,
                        annual_leave_remaining, annual_leave_used, open_tickets
                    FROM v_admin_users_summary
                    ORDER BY employee_id
                    """
                )
                return [_serialize(r) for r in cur.fetchall()]

    def list_all_tickets(
        self,
        *,
        category: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(limit, 500))
        clauses: list[str] = []
        params: list[Any] = []
        if category and category.upper() in {"HR", "IT"}:
            clauses.append("t.category = %s")
            params.append(category.upper())
        if status and status.lower() != "all":
            clauses.append("t.status = %s")
            params.append(status.lower())
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(safe_limit)
        with scoped_connection(self._pool, admin_mode=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT
                        t.ticket_id,
                        t.employee_id,
                        e.name AS employee_name,
                        e.work_email,
                        d.name AS department,
                        t.category,
                        t.summary,
                        t.description,
                        t.priority,
                        t.status,
                        t.monday_item_id,
                        t.monday_url,
                        t.sync_note,
                        t.created_at,
                        t.updated_at
                    FROM tickets t
                    JOIN employees e ON e.employee_id = t.employee_id
                    JOIN departments d ON d.department_id = e.department_id
                    {where_sql}
                    ORDER BY t.created_at DESC
                    LIMIT %s
                    """,
                    params,
                )
                return [_serialize(r) for r in cur.fetchall()]

    def admin_update_ticket_status(
        self,
        ticket_id: str,
        *,
        new_status: str,
        note: str | None = None,
    ) -> dict[str, Any] | None:
        with scoped_connection(self._pool, admin_mode=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE tickets
                    SET status = %s,
                        sync_note = COALESCE(%s, sync_note),
                        updated_at = now()
                    WHERE ticket_id = %s::uuid
                    RETURNING ticket_id, employee_id, category, summary, priority,
                              status, monday_item_id, monday_url, sync_note, updated_at
                    """,
                    (new_status, note, ticket_id),
                )
                row = cur.fetchone()
                return _serialize(row) if row else None

    def get_admin_overview_stats(self) -> dict[str, Any]:
        with scoped_connection(self._pool, admin_mode=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS cnt FROM employees WHERE active = TRUE")
                active_users = int(cur.fetchone()["cnt"])
                cur.execute("SELECT COUNT(*) AS cnt FROM tickets")
                total_tickets = int(cur.fetchone()["cnt"])
                cur.execute("SELECT COUNT(*) AS cnt FROM tickets WHERE status NOT IN ('resolved', 'closed')")
                open_tickets = int(cur.fetchone()["cnt"])
                cur.execute("SELECT COUNT(*) AS cnt FROM tickets WHERE status = 'pending_sync'")
                pending_sync = int(cur.fetchone()["cnt"])
                cur.execute("SELECT COUNT(*) AS cnt FROM documents WHERE status = 'published'")
                published_docs = int(cur.fetchone()["cnt"])
                cur.execute("SELECT COUNT(*) AS cnt FROM documents WHERE status = 'quarantined'")
                quarantined_docs = int(cur.fetchone()["cnt"])
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM audit_log WHERE event_type IN ('input_guard_blocked', 'domain_refused')"
                )
                guard_blocks = int(cur.fetchone()["cnt"])
                cur.execute("SELECT COUNT(*) AS cnt FROM audit_log WHERE event_type = 'mcp_tool_called'")
                mcp_calls = int(cur.fetchone()["cnt"])
        return {
            "active_users": active_users,
            "total_tickets": total_tickets,
            "open_tickets": open_tickets,
            "pending_sync_tickets": pending_sync,
            "published_docs": published_docs,
            "quarantined_docs": quarantined_docs,
            "guard_blocks": guard_blocks,
            "mcp_calls": mcp_calls,
        }

    def list_audit_logs_filtered(
        self,
        *,
        event_type: str | None = None,
        employee_id: str | None = None,
        limit: int = 150,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(limit, 500))
        clauses: list[str] = []
        params: list[Any] = []
        if event_type and event_type != "all":
            clauses.append("event_type = %s")
            params.append(event_type)
        if employee_id and employee_id.strip():
            clauses.append("UPPER(employee_id) = UPPER(%s)")
            params.append(employee_id.strip())
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(safe_limit)
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT audit_id, ts, request_id, employee_id, event_type, detail
                    FROM audit_log
                    {where_sql}
                    ORDER BY ts DESC
                    LIMIT %s
                    """,
                    params,
                )
                return [_serialize(r) for r in cur.fetchall()]

    def delete_document_record(self, doc_id: str) -> dict[str, Any] | None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM documents WHERE doc_id = %s::uuid RETURNING doc_id, title, category",
                    (doc_id,),
                )
                row = cur.fetchone()
            conn.commit()
            return _serialize(row) if row else None

    # ---------- Enterprise one-time Admin Invite & Role management ----------
    def create_admin_invite(
        self,
        *,
        email: str,
        role: str,
        token_hash: str,
        invited_by: str,
        expires_hours: int = 24,
    ) -> dict[str, Any]:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO admin_invites (email, role, token_hash, invited_by, expires_at)
                    VALUES (%s, %s, %s, %s, now() + make_interval(hours => %s))
                    RETURNING invite_id, email, role, invited_by, expires_at, used_at, revoked_at, created_at
                    """,
                    (email.strip().lower(), role, token_hash, invited_by, int(expires_hours)),
                )
                row = _serialize(cur.fetchone())
            conn.commit()
            return row

    def list_admin_invites(self, limit: int = 100) -> list[dict[str, Any]]:
        safe_limit = max(1, min(limit, 200))
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT i.invite_id, i.email, i.role, i.invited_by,
                           e.name AS invited_by_name,
                           i.expires_at, i.used_at, i.revoked_at, i.created_at
                    FROM admin_invites i
                    LEFT JOIN employees e ON e.employee_id = i.invited_by
                    ORDER BY i.created_at DESC
                    LIMIT %s
                    """,
                    (safe_limit,),
                )
                return [_serialize(r) for r in cur.fetchall()]

    def revoke_admin_invite(self, invite_id: str) -> dict[str, Any] | None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE admin_invites
                    SET revoked_at = now()
                    WHERE invite_id = %s::uuid
                      AND used_at IS NULL
                      AND revoked_at IS NULL
                    RETURNING invite_id, email, role, revoked_at
                    """,
                    (invite_id,),
                )
                row = cur.fetchone()
            conn.commit()
            return _serialize(row) if row else None

    def get_admin_invite_by_hash(self, token_hash: str) -> dict[str, Any] | None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT invite_id, email, role, invited_by, expires_at, used_at, revoked_at,
                           (expires_at <= now()) AS expired
                    FROM admin_invites
                    WHERE token_hash = %s
                    LIMIT 1
                    """,
                    (token_hash,),
                )
                row = cur.fetchone()
                return _serialize(row) if row else None

    def mark_admin_invite_used(self, invite_id: str) -> bool:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE admin_invites
                    SET used_at = now()
                    WHERE invite_id = %s::uuid
                      AND used_at IS NULL
                      AND revoked_at IS NULL
                      AND expires_at > now()
                    RETURNING invite_id
                    """,
                    (invite_id,),
                )
                ok = cur.fetchone() is not None
            conn.commit()
            return ok

    def update_employee_role(self, employee_id: str, new_role: str) -> dict[str, Any] | None:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT employee_id, name, role FROM fn_update_employee_role(%s, %s)",
                    (employee_id, new_role),
                )
                row = cur.fetchone()
            conn.commit()
            return _serialize(row) if row else None
