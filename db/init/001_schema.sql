-- =============================================================================
-- 001_schema.sql — HR & IT Helpdesk Agent Core Relational Schema
-- Matches hr-it-helpdesk-architecture.md §14
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS departments (
    department_id VARCHAR(10) PRIMARY KEY,
    name VARCHAR(80) NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    head_role_title VARCHAR(100) NOT NULL DEFAULT '',
    helpdesk_channel VARCHAR(120) NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS employees (
    employee_id VARCHAR(10) PRIMARY KEY CHECK (employee_id ~ '^E[0-9]{3,6}$'),
    name VARCHAR(120) NOT NULL,
    work_email VARCHAR(160) NOT NULL UNIQUE,
    designation VARCHAR(80) NOT NULL,
    department_id VARCHAR(10) NOT NULL REFERENCES departments(department_id),
    manager_id VARCHAR(10) REFERENCES employees(employee_id),
    work_location VARCHAR(80) NOT NULL DEFAULT 'Hyderabad',
    joining_date DATE NOT NULL DEFAULT CURRENT_DATE,
    role VARCHAR(20) NOT NULL DEFAULT 'employee' CHECK (role IN ('employee', 'hr_admin', 'it_admin')),
    active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS employee_credentials (
    employee_id VARCHAR(10) PRIMARY KEY REFERENCES employees(employee_id) ON DELETE CASCADE,
    password_hash TEXT NOT NULL,
    last_login TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS leave_types (
    leave_type VARCHAR(30) PRIMARY KEY,
    description TEXT NOT NULL DEFAULT '',
    carry_forward_allowed BOOLEAN NOT NULL DEFAULT FALSE,
    carry_forward_max INT NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS leave_balances (
    employee_id VARCHAR(10) NOT NULL REFERENCES employees(employee_id) ON DELETE CASCADE,
    leave_type VARCHAR(30) NOT NULL REFERENCES leave_types(leave_type),
    year INT NOT NULL CHECK (year BETWEEN 2000 AND 2100),
    entitled NUMERIC(5, 1) NOT NULL CHECK (entitled >= 0),
    used NUMERIC(5, 1) NOT NULL DEFAULT 0 CHECK (used >= 0),
    carried_forward NUMERIC(5, 1) NOT NULL DEFAULT 0 CHECK (carried_forward >= 0),
    remaining NUMERIC(5, 1) GENERATED ALWAYS AS (entitled + carried_forward - used) STORED,
    PRIMARY KEY (employee_id, leave_type, year)
);

CREATE TABLE IF NOT EXISTS leave_requests (
    request_id BIGSERIAL PRIMARY KEY,
    employee_id VARCHAR(10) NOT NULL REFERENCES employees(employee_id) ON DELETE CASCADE,
    leave_type VARCHAR(30) NOT NULL REFERENCES leave_types(leave_type),
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    days NUMERIC(4, 1) NOT NULL CHECK (days > 0),
    reason TEXT NOT NULL DEFAULT '',
    status VARCHAR(15) NOT NULL CHECK (status IN ('pending', 'approved', 'rejected', 'cancelled')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (end_date >= start_date)
);
CREATE INDEX IF NOT EXISTS ix_leave_req_emp_date ON leave_requests (employee_id, start_date DESC);

CREATE TABLE IF NOT EXISTS ticket_drafts (
    draft_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    employee_id VARCHAR(10) NOT NULL REFERENCES employees(employee_id) ON DELETE CASCADE,
    category VARCHAR(10) NOT NULL CHECK (category IN ('IT', 'HR')),
    summary VARCHAR(200) NOT NULL,
    description TEXT NOT NULL,
    priority VARCHAR(10) NOT NULL DEFAULT 'normal' CHECK (priority IN ('low', 'normal', 'high')),
    draft_hash TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    state VARCHAR(12) NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'confirmed', 'cancelled', 'expired')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_ticket_drafts_emp ON ticket_drafts (employee_id, created_at DESC);

CREATE TABLE IF NOT EXISTS tickets (
    ticket_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    employee_id VARCHAR(10) NOT NULL REFERENCES employees(employee_id) ON DELETE CASCADE,
    category VARCHAR(10) NOT NULL CHECK (category IN ('IT', 'HR')),
    summary VARCHAR(200) NOT NULL,
    description TEXT NOT NULL,
    priority VARCHAR(10) NOT NULL CHECK (priority IN ('low', 'normal', 'high')),
    status VARCHAR(15) NOT NULL DEFAULT 'creating'
        CHECK (status IN ('creating', 'pending_sync', 'open', 'in_progress', 'resolved', 'closed', 'failed')),
    idempotency_key TEXT NOT NULL UNIQUE,
    monday_item_id VARCHAR(30) UNIQUE,
    monday_url TEXT,
    sync_note TEXT,
    retry_count INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_tickets_emp ON tickets (employee_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_tickets_pending_sync ON tickets (status) WHERE status = 'pending_sync';

CREATE TABLE IF NOT EXISTS documents (
    doc_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title VARCHAR(200) NOT NULL,
    filename VARCHAR(255) NOT NULL,
    category VARCHAR(5) NOT NULL CHECK (category IN ('HR', 'IT')),
    audience VARCHAR(20) NOT NULL DEFAULT 'employee' CHECK (audience IN ('employee', 'hr_admin', 'all')),
    version VARCHAR(20) NOT NULL DEFAULT '1.0',
    effective_date DATE,
    sha256 CHAR(64) NOT NULL UNIQUE,
    chunk_count INT NOT NULL DEFAULT 0,
    status VARCHAR(12) NOT NULL DEFAULT 'quarantined'
        CHECK (status IN ('quarantined', 'published', 'superseded', 'rejected')),
    uploaded_by VARCHAR(10) REFERENCES employees(employee_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS document_ingest_log (
    id BIGSERIAL PRIMARY KEY,
    doc_id UUID REFERENCES documents(doc_id) ON DELETE CASCADE,
    ts TIMESTAMPTZ NOT NULL DEFAULT now(),
    result VARCHAR(30) NOT NULL,
    detail TEXT NOT NULL DEFAULT ''
);

-- Stores validated assistant messages so POST /voice/speak takes message_id (never raw text)
CREATE TABLE IF NOT EXISTS messages (
    message_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id VARCHAR(80) NOT NULL,
    employee_id VARCHAR(10) NOT NULL REFERENCES employees(employee_id) ON DELETE CASCADE,
    role VARCHAR(15) NOT NULL CHECK (role IN ('user', 'assistant')),
    input_mode VARCHAR(10) NOT NULL DEFAULT 'text' CHECK (input_mode IN ('text', 'voice')),
    content TEXT NOT NULL,
    origin VARCHAR(15) NOT NULL DEFAULT 'llm' CHECK (origin IN ('llm', 'application')),
    validated BOOLEAN NOT NULL DEFAULT FALSE,
    sources JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_messages_emp_thread ON messages (employee_id, thread_id, created_at);

CREATE TABLE IF NOT EXISTS audit_log (
    audit_id BIGSERIAL PRIMARY KEY,
    ts TIMESTAMPTZ NOT NULL DEFAULT now(),
    request_id VARCHAR(64),
    employee_id VARCHAR(10),
    event_type VARCHAR(50) NOT NULL,
    detail JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS ix_audit_ts ON audit_log (ts);
CREATE INDEX IF NOT EXISTS ix_audit_emp ON audit_log (employee_id, ts);

-- Single-use, expiring, hashed admin invitations (no static shared signup code)
CREATE TABLE IF NOT EXISTS admin_invites (
    invite_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email VARCHAR(160) NOT NULL,
    role VARCHAR(20) NOT NULL CHECK (role IN ('hr_admin', 'it_admin')),
    token_hash CHAR(64) NOT NULL UNIQUE,
    invited_by VARCHAR(10) NOT NULL REFERENCES employees(employee_id),
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_admin_invites_email ON admin_invites (LOWER(email));
