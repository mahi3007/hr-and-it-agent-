#!/usr/bin/env bash
set -euo pipefail

APP_PW="${APP_DB_PASSWORD:-change_me_app_pw}"
MCP_PW="${MCP_DB_PASSWORD:-change_me_mcp_ro_pw}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v app_pw="$APP_PW" -v mcp_pw="$MCP_PW" <<-'EOSQL'

-- Create least-privilege runtime roles (idempotent)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'helpdesk_app') THEN
        CREATE ROLE helpdesk_app LOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'helpdesk_mcp_ro') THEN
        CREATE ROLE helpdesk_mcp_ro LOGIN;
    END IF;
END
$$;

SELECT format('ALTER ROLE helpdesk_app WITH PASSWORD %L', :'app_pw') \gexec
SELECT format('ALTER ROLE helpdesk_mcp_ro WITH PASSWORD %L', :'mcp_pw') \gexec

-- Restrict default public schema creation
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO helpdesk_app, helpdesk_mcp_ro;
-- Allow helpdesk_app to manage LangGraph checkpoint tables in public schema
GRANT CREATE ON SCHEMA public TO helpdesk_app;

-- =============================================================================
-- Safe identity-scoped views for the MCP server (and UI convenience reads)
-- Filtered strictly on current_setting('app.employee_id', true).
-- NO phone, personal email, home address, DOB, or salary exists here.
-- =============================================================================
CREATE OR REPLACE VIEW v_my_profile AS
SELECT
    e.employee_id,
    e.name,
    e.work_email,
    e.designation,
    e.work_location,
    e.joining_date,
    e.role,
    d.department_id,
    d.name AS department,
    m.name AS manager_name
FROM employees e
JOIN departments d ON d.department_id = e.department_id
LEFT JOIN employees m ON m.employee_id = e.manager_id
WHERE e.employee_id = NULLIF(current_setting('app.employee_id', true), '')
  AND e.active = TRUE;

CREATE OR REPLACE VIEW v_my_department AS
SELECT
    d.department_id,
    d.name,
    d.description,
    d.head_role_title,
    d.helpdesk_channel
FROM departments d
WHERE (
    NULLIF(current_setting('app.employee_id', true), '') IS NOT NULL
    AND (
        NULLIF(current_setting('app.department_filter', true), '') IS NULL
        OR LOWER(d.name) = LOWER(current_setting('app.department_filter', true))
        OR LOWER(d.department_id) = LOWER(current_setting('app.department_filter', true))
    )
);

CREATE OR REPLACE VIEW v_my_leave_balances AS
SELECT
    lb.employee_id,
    lb.leave_type,
    lt.description AS leave_type_description,
    lt.carry_forward_allowed,
    lt.carry_forward_max,
    lb.year,
    lb.entitled,
    lb.used,
    lb.carried_forward,
    lb.remaining
FROM leave_balances lb
JOIN leave_types lt ON lt.leave_type = lb.leave_type
WHERE lb.employee_id = NULLIF(current_setting('app.employee_id', true), '');

CREATE OR REPLACE VIEW v_my_leave_history AS
SELECT
    lr.request_id,
    lr.employee_id,
    lr.leave_type,
    lr.start_date,
    lr.end_date,
    lr.days,
    lr.reason,
    lr.status,
    lr.created_at
FROM leave_requests lr
WHERE lr.employee_id = NULLIF(current_setting('app.employee_id', true), '');

CREATE OR REPLACE VIEW v_my_tickets AS
SELECT
    t.ticket_id,
    t.employee_id,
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
WHERE t.employee_id = NULLIF(current_setting('app.employee_id', true), '');

-- =============================================================================
-- Row-Level Security (second layer on base tables)
-- =============================================================================
ALTER TABLE leave_balances ENABLE ROW LEVEL SECURITY;
ALTER TABLE leave_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE tickets ENABLE ROW LEVEL SECURITY;
ALTER TABLE ticket_drafts ENABLE ROW LEVEL SECURITY;
ALTER TABLE messages ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_leave_balances_self ON leave_balances;
CREATE POLICY rls_leave_balances_self ON leave_balances
    USING (
        employee_id = NULLIF(current_setting('app.employee_id', true), '')
        OR current_setting('app.admin_mode', true) = 'on'
    );

DROP POLICY IF EXISTS rls_leave_requests_self ON leave_requests;
CREATE POLICY rls_leave_requests_self ON leave_requests
    USING (
        employee_id = NULLIF(current_setting('app.employee_id', true), '')
        OR current_setting('app.admin_mode', true) = 'on'
    );

DROP POLICY IF EXISTS rls_tickets_self ON tickets;
CREATE POLICY rls_tickets_self ON tickets
    USING (
        employee_id = NULLIF(current_setting('app.employee_id', true), '')
        OR current_setting('app.admin_mode', true) = 'on'
    )
    WITH CHECK (
        employee_id = NULLIF(current_setting('app.employee_id', true), '')
        OR current_setting('app.admin_mode', true) = 'on'
    );

DROP POLICY IF EXISTS rls_ticket_drafts_self ON ticket_drafts;
CREATE POLICY rls_ticket_drafts_self ON ticket_drafts
    USING (
        employee_id = NULLIF(current_setting('app.employee_id', true), '')
        OR current_setting('app.admin_mode', true) = 'on'
    )
    WITH CHECK (
        employee_id = NULLIF(current_setting('app.employee_id', true), '')
        OR current_setting('app.admin_mode', true) = 'on'
    );

DROP POLICY IF EXISTS rls_messages_self ON messages;
CREATE POLICY rls_messages_self ON messages
    USING (
        employee_id = NULLIF(current_setting('app.employee_id', true), '')
        OR current_setting('app.admin_mode', true) = 'on'
    )
    WITH CHECK (
        employee_id = NULLIF(current_setting('app.employee_id', true), '')
        OR current_setting('app.admin_mode', true) = 'on'
    );

-- =============================================================================
-- Grants: Strict Separation Between helpdesk_mcp_ro and helpdesk_app
-- =============================================================================
-- helpdesk_mcp_ro: SELECT ONLY on v_my_* safe views! ZERO base table access!
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM helpdesk_mcp_ro;
GRANT SELECT ON v_my_profile, v_my_department, v_my_leave_balances, v_my_leave_history, v_my_tickets TO helpdesk_mcp_ro;

CREATE OR REPLACE VIEW v_admin_users_summary AS
SELECT
    e.employee_id,
    e.name,
    e.work_email,
    e.designation,
    d.name AS department,
    e.work_location,
    e.joining_date,
    e.role,
    e.active,
    c.last_login,
    COALESCE(lb.remaining, 0) AS annual_leave_remaining,
    COALESCE(lb.used, 0) AS annual_leave_used,
    COALESCE(tk.open_tickets, 0) AS open_tickets
FROM employees e
JOIN departments d ON d.department_id = e.department_id
LEFT JOIN employee_credentials c ON c.employee_id = e.employee_id
LEFT JOIN leave_balances lb
    ON lb.employee_id = e.employee_id AND lb.leave_type = 'annual'
   AND lb.year = COALESCE(NULLIF(current_setting('app.summary_year', true), '')::int, 2026)
LEFT JOIN (
    SELECT employee_id, COUNT(*) AS open_tickets
    FROM tickets
    WHERE status NOT IN ('resolved', 'closed')
    GROUP BY employee_id
) tk ON tk.employee_id = e.employee_id
WHERE current_setting('app.admin_mode', true) = 'on';

-- helpdesk_app: Auth, ticketing, documents, messages, audit, UI reads via views
GRANT SELECT ON departments, employees, leave_types TO helpdesk_app;
GRANT SELECT, INSERT, UPDATE ON employee_credentials TO helpdesk_app;
GRANT SELECT ON v_my_profile, v_my_department, v_my_leave_balances, v_my_leave_history, v_my_tickets, v_admin_users_summary TO helpdesk_app;
GRANT SELECT, INSERT, UPDATE ON ticket_drafts, tickets, documents, document_ingest_log, messages, admin_invites TO helpdesk_app;
GRANT SELECT, INSERT, DELETE ON audit_log TO helpdesk_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO helpdesk_app;

-- Security-definer role update helper (admins can promote/demote without direct UPDATE grant on employees)
CREATE OR REPLACE FUNCTION fn_update_employee_role(
    p_employee_id VARCHAR,
    p_role VARCHAR
)
RETURNS TABLE (
    employee_id VARCHAR,
    name VARCHAR,
    role VARCHAR
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    IF p_role NOT IN ('employee', 'hr_admin', 'it_admin') THEN
        RAISE EXCEPTION 'Invalid role';
    END IF;
    UPDATE employees e SET role = p_role WHERE UPPER(e.employee_id) = UPPER(p_employee_id);
    RETURN QUERY
        SELECT e.employee_id, e.name, e.role
        FROM employees e
        WHERE UPPER(e.employee_id) = UPPER(p_employee_id);
END;
$$;

GRANT EXECUTE ON FUNCTION fn_update_employee_role(VARCHAR, VARCHAR) TO helpdesk_app;

-- Security-definer registration helper (keeps base tables least-privilege!)
CREATE OR REPLACE FUNCTION fn_register_employee(
    p_name VARCHAR,
    p_email VARCHAR,
    p_dept_id VARCHAR,
    p_designation VARCHAR,
    p_role VARCHAR,
    p_password_hash TEXT,
    p_location VARCHAR
)
RETURNS TABLE (
    employee_id VARCHAR,
    name VARCHAR,
    work_email VARCHAR,
    department_id VARCHAR,
    department VARCHAR,
    role VARCHAR
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_next_num INT;
    v_emp_id VARCHAR(10);
    v_dept_name VARCHAR(80);
BEGIN
    IF p_role NOT IN ('employee', 'hr_admin', 'it_admin') THEN
        RAISE EXCEPTION 'Invalid role';
    END IF;
    SELECT COALESCE(MAX(SUBSTRING(e.employee_id FROM 2)::int), 100) + 1
      INTO v_next_num
      FROM employees e;
    v_emp_id := 'E' || v_next_num::text;

    INSERT INTO employees (employee_id, name, work_email, designation, department_id, work_location, joining_date, role, active)
    VALUES (v_emp_id, p_name, LOWER(p_email), p_designation, p_dept_id, p_location, CURRENT_DATE, p_role, TRUE);

    INSERT INTO employee_credentials (employee_id, password_hash)
    VALUES (v_emp_id, p_password_hash);

    INSERT INTO leave_balances (employee_id, leave_type, year, entitled, used, carried_forward) VALUES
        (v_emp_id, 'annual', 2026, 24, 0, 0),
        (v_emp_id, 'sick',   2026, 12, 0, 0),
        (v_emp_id, 'casual', 2026, 6,  0, 0);

    SELECT d.name INTO v_dept_name FROM departments d WHERE d.department_id = p_dept_id;

    RETURN QUERY SELECT v_emp_id, p_name, LOWER(p_email)::VARCHAR, p_dept_id, v_dept_name, p_role;
END;
$$;

GRANT EXECUTE ON FUNCTION fn_register_employee(VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, TEXT, VARCHAR) TO helpdesk_app;

-- Default deny on write for helpdesk_mcp_ro
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM helpdesk_mcp_ro;

EOSQL
