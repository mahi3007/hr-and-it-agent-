export interface AuthSession {
  access_token: string;
  token_type: string;
  expires_in: number;
  employee_id: string;
  name: string;
  department: string;
  roles: string[];
}

export interface Citation {
  marker?: string;
  doc_id?: string;
  doc: string;
  category?: string;
  version?: string;
  page?: string | number;
  section?: string;
  score?: number;
}

export interface TicketDraft {
  type?: string;
  draft_id: string;
  category: 'IT' | 'HR';
  summary: string;
  description: string;
  priority: 'low' | 'normal' | 'high';
  draft_hash?: string;
  expires_at?: string;
}

export interface TicketRecord {
  ticket_id: string;
  employee_id?: string;
  employee_name?: string;
  work_email?: string;
  department?: string;
  category: string;
  summary: string;
  description?: string;
  priority: string;
  status: string;
  monday_item_id?: string | null;
  monday_url?: string | null;
  sync_note?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface LeaveBalance {
  employee_id: string;
  leave_type: string;
  leave_type_description?: string;
  carry_forward_allowed?: boolean;
  carry_forward_max?: number;
  year: number;
  entitled: number;
  used: number;
  carried_forward: number;
  remaining: number;
}

export interface LeaveHistoryItem {
  request_id: number;
  leave_type: string;
  start_date: string;
  end_date: string;
  days: number;
  reason?: string;
  status: string;
}

export interface PolicyDoc {
  doc_id: string;
  title: string;
  filename: string;
  category: string;
  audience: string;
  version: string;
  effective_date?: string | null;
  chunk_count: number;
  status: string;
  created_at?: string;
}

export interface AdminOverview {
  stats: {
    active_users: number;
    total_tickets: number;
    open_tickets: number;
    pending_sync_tickets: number;
    published_docs: number;
    quarantined_docs: number;
    guard_blocks: number;
    mcp_calls: number;
  };
  qdrant: {
    collection?: string;
    exists?: boolean;
    points_count?: number;
    status?: string;
    vector_size?: number;
    distance?: string;
  };
  langsmith: {
    enabled: boolean;
    project: string;
    endpoint: string;
    dashboard_url?: string | null;
  };
  llm: { provider: string; model: string };
  monday_configured: boolean;
}

export interface AdminUser {
  employee_id: string;
  name: string;
  work_email: string;
  designation: string;
  department: string;
  work_location: string;
  joining_date: string;
  role: string;
  active: boolean;
  last_login?: string | null;
  annual_leave_remaining: number;
  annual_leave_used: number;
  open_tickets: number;
}

export interface AuditLogRow {
  audit_id: number;
  ts: string;
  request_id?: string | null;
  employee_id?: string | null;
  event_type: string;
  detail: Record<string, unknown>;
}

export interface AdminInvite {
  invite_id: string;
  email: string;
  role: 'hr_admin' | 'it_admin';
  invited_by: string;
  invited_by_name?: string | null;
  expires_at: string;
  used_at?: string | null;
  revoked_at?: string | null;
  created_at?: string;
  invite_path?: string;
  token?: string;
}

const API_BASE = '/api/v1';

function authHeaders(token: string | null): Record<string, string> {
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function parseError(resp: Response, notifyUnauthorized = true): Promise<string> {
  if (resp.status === 401 && notifyUnauthorized) {
    window.dispatchEvent(new Event('ally:unauthorized'));
  }
  try {
    const j = await resp.json();
    return j.detail || j.error?.message || `HTTP ${resp.status}`;
  } catch {
    return `HTTP ${resp.status}`;
  }
}

export const api = {
  async login(employee_id: string, password: string): Promise<AuthSession> {
    const r = await fetch(`${API_BASE}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ employee_id, password }),
    });
    if (!r.ok) throw new Error(await parseError(r, false));
    return r.json();
  },

  async signup(payload: {
    name: string;
    work_email: string;
    department_id: 'ENG' | 'HR' | 'IT';
    password: string;
  }): Promise<AuthSession> {
    const r = await fetch(`${API_BASE}/auth/signup`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!r.ok) throw new Error(await parseError(r, false));
    return r.json();
  },

  async verifyAdminInvite(token: string): Promise<{
    email: string;
    role: 'hr_admin' | 'it_admin';
    expires_at: string;
  }> {
    const r = await fetch(`${API_BASE}/auth/invite/${encodeURIComponent(token)}`);
    if (!r.ok) throw new Error(await parseError(r, false));
    return r.json();
  },

  async acceptAdminInvite(payload: {
    token: string;
    name: string;
    password: string;
  }): Promise<AuthSession> {
    const r = await fetch(`${API_BASE}/auth/accept-invite`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!r.ok) throw new Error(await parseError(r, false));
    return r.json();
  },

  async logout(token: string | null): Promise<void> {
    if (!token) return;
    await fetch(`${API_BASE}/auth/logout`, { method: 'POST', headers: authHeaders(token) }).catch(() => {});
  },

  async getReady(): Promise<Record<string, unknown>> {
    const r = await fetch('/ready');
    return r.json();
  },

  async getGuardrailSummary(token: string): Promise<{
    prompt_injection: number;
    out_of_domain: number;
    cross_user: number;
    total_blocked: number;
  }> {
    const r = await fetch(`${API_BASE}/auth/guardrail-summary`, { headers: authHeaders(token) });
    if (r.status === 401) window.dispatchEvent(new Event('ally:unauthorized'));
    if (!r.ok) return { prompt_injection: 0, out_of_domain: 0, cross_user: 0, total_blocked: 0 };
    return r.json();
  },

  async getProfile(token: string) {
    const r = await fetch(`${API_BASE}/employees/me`, { headers: authHeaders(token) });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async getLeaveBalance(token: string, year = 2026): Promise<{ year: number; balances: LeaveBalance[] }> {
    const r = await fetch(`${API_BASE}/employees/me/leave-balance?year=${year}`, {
      headers: authHeaders(token),
    });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async getLeaveHistory(token: string): Promise<{ items: LeaveHistoryItem[] }> {
    const r = await fetch(`${API_BASE}/employees/me/leave-history?limit=50`, {
      headers: authHeaders(token),
    });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async listTickets(token: string): Promise<{ items: TicketRecord[] }> {
    const r = await fetch(`${API_BASE}/tickets?limit=50`, { headers: authHeaders(token) });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async refreshTicketStatus(token: string, ticketId: string): Promise<TicketRecord & { source?: string }> {
    const r = await fetch(`${API_BASE}/tickets/${ticketId}/status?refresh=true`, {
      headers: authHeaders(token),
    });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async confirmDraft(token: string, draftId: string, note = '') {
    const r = await fetch(`${API_BASE}/tickets/drafts/${draftId}/confirm`, {
      method: 'POST',
      headers: { ...authHeaders(token), 'Content-Type': 'application/json' },
      body: JSON.stringify(note ? { note } : {}),
    });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async cancelDraft(token: string, draftId: string) {
    await fetch(`${API_BASE}/tickets/drafts/${draftId}/cancel`, {
      method: 'POST',
      headers: authHeaders(token),
    });
  },

  async chatSync(
    token: string,
    payload: { message?: string; thread_id?: string; input_mode?: 'text' | 'voice' },
  ) {
    const r = await fetch(`${API_BASE}/chat`, {
      method: 'POST',
      headers: { ...authHeaders(token), 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async streamChat(
    token: string,
    payload: {
      message?: string;
      thread_id?: string;
      input_mode?: 'text' | 'voice';
      resume?: { draft_id: string; action: 'confirm' | 'cancel'; draft_hash?: string };
    },
    onEvent: (event: string, data: Record<string, unknown>) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    const r = await fetch(`${API_BASE}/chat/stream`, {
      method: 'POST',
      headers: { ...authHeaders(token), 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal,
    });
    if (!r.ok || !r.body) throw new Error(await parseError(r));

    const reader = r.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split('\n\n');
      buffer = blocks.pop() || '';
      for (const block of blocks) {
        if (!block.trim() || block.startsWith(':')) continue;
        let eventName = 'message';
        const dataLines: string[] = [];
        for (const line of block.split('\n')) {
          if (line.startsWith('event:')) eventName = line.slice(6).trim();
          else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
        }
        if (dataLines.length) {
          try {
            onEvent(eventName, JSON.parse(dataLines.join('\n')));
          } catch {
            onEvent(eventName, { raw: dataLines.join('\n') });
          }
        }
      }
    }
  },

  async transcribe(token: string, blob: Blob, filename = 'mic.webm'): Promise<{
    transcript: string;
    language: string;
    duration_s: number;
  }> {
    const fd = new FormData();
    fd.append('audio', blob, filename);
    const r = await fetch(`${API_BASE}/voice/transcribe`, {
      method: 'POST',
      headers: authHeaders(token),
      body: fd,
    });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async speak(token: string, messageId: string): Promise<Blob> {
    const r = await fetch(`${API_BASE}/voice/speak`, {
      method: 'POST',
      headers: { ...authHeaders(token), 'Content-Type': 'application/json' },
      body: JSON.stringify({ message_id: messageId }),
    });
    if (!r.ok) throw new Error(await parseError(r));
    return r.blob();
  },

  async listDocuments(token: string, category?: string, includeAll = false): Promise<{ items: PolicyDoc[] }> {
    const qs = new URLSearchParams();
    if (category && category !== 'All') qs.set('category', category);
    if (includeAll) qs.set('include_all_statuses', 'true');
    const r = await fetch(`${API_BASE}/documents?${qs.toString()}`, { headers: authHeaders(token) });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async ingestDocument(
    token: string,
    payload: {
      file: File;
      title: string;
      category: string;
      version: string;
      effective_date: string;
      audience: string;
    },
  ) {
    const fd = new FormData();
    fd.append('file', payload.file);
    fd.append('title', payload.title);
    fd.append('category', payload.category);
    fd.append('version', payload.version);
    fd.append('effective_date', payload.effective_date);
    fd.append('audience', payload.audience);
    const r = await fetch(`${API_BASE}/documents/ingest`, {
      method: 'POST',
      headers: authHeaders(token),
      body: fd,
    });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async publishDocument(token: string, docId: string) {
    const r = await fetch(`${API_BASE}/documents/${docId}/publish`, {
      method: 'POST',
      headers: authHeaders(token),
    });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async deleteDocument(token: string, docId: string) {
    const r = await fetch(`${API_BASE}/admin/documents/${docId}`, {
      method: 'DELETE',
      headers: authHeaders(token),
    });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async getAdminOverview(token: string): Promise<AdminOverview> {
    const r = await fetch(`${API_BASE}/admin/overview`, { headers: authHeaders(token) });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async listAdminUsers(token: string): Promise<{ items: AdminUser[] }> {
    const r = await fetch(`${API_BASE}/admin/users?year=2026`, { headers: authHeaders(token) });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async listAdminTickets(token: string, category?: string, status?: string): Promise<{ items: TicketRecord[] }> {
    const qs = new URLSearchParams({ limit: '100' });
    if (category && category !== 'All') qs.set('category', category);
    if (status && status !== 'All') qs.set('status', status);
    const r = await fetch(`${API_BASE}/admin/tickets?${qs.toString()}`, { headers: authHeaders(token) });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async updateAdminTicket(token: string, ticketId: string, status: string, note = '') {
    const r = await fetch(`${API_BASE}/admin/tickets/${ticketId}/status`, {
      method: 'POST',
      headers: { ...authHeaders(token), 'Content-Type': 'application/json' },
      body: JSON.stringify({ status, note: note || null }),
    });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async getAdminAuditLogs(token: string, eventType = 'all', employeeId = ''): Promise<{ items: AuditLogRow[] }> {
    const qs = new URLSearchParams({ limit: '150' });
    if (eventType && eventType !== 'all') qs.set('event_type', eventType);
    if (employeeId.trim()) qs.set('employee_id', employeeId.trim());
    const r = await fetch(`${API_BASE}/admin/audit-logs?${qs.toString()}`, { headers: authHeaders(token) });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async createAdminInvite(
    token: string,
    payload: { email: string; role: 'hr_admin' | 'it_admin'; expires_hours: number },
  ): Promise<AdminInvite> {
    const r = await fetch(`${API_BASE}/admin/invites`, {
      method: 'POST',
      headers: { ...authHeaders(token), 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async listAdminInvites(token: string): Promise<{ items: AdminInvite[] }> {
    const r = await fetch(`${API_BASE}/admin/invites`, { headers: authHeaders(token) });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async revokeAdminInvite(token: string, inviteId: string) {
    const r = await fetch(`${API_BASE}/admin/invites/${inviteId}/revoke`, {
      method: 'POST',
      headers: authHeaders(token),
    });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },

  async updateEmployeeRole(
    token: string,
    employeeId: string,
    role: 'employee' | 'hr_admin' | 'it_admin',
  ) {
    const r = await fetch(`${API_BASE}/admin/users/${encodeURIComponent(employeeId)}/role`, {
      method: 'POST',
      headers: { ...authHeaders(token), 'Content-Type': 'application/json' },
      body: JSON.stringify({ role }),
    });
    if (!r.ok) throw new Error(await parseError(r));
    return r.json();
  },
};
