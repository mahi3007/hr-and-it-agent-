import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Check, Copy, MailPlus, Search, Ticket, UserPlus, X } from 'lucide-react';
import { WorkspaceLayout } from '../../components/WorkspaceLayout';
import { useAuth } from '../../context/AuthContext';
import { AdminInvite, AdminUser, api } from '../../lib/api';

export const EmployeesPage: React.FC = () => {
  const { session, token } = useAuth();
  const navigate = useNavigate();
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [invites, setInvites] = useState<AdminInvite[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [deptFilter, setDeptFilter] = useState<string>('All');
  const [search, setSearch] = useState('');

  // Invite Admin modal state
  const [inviteOpen, setInviteOpen] = useState(false);
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState<'hr_admin' | 'it_admin'>('it_admin');
  const [inviteHours, setInviteHours] = useState(24);
  const [inviteBusy, setInviteBusy] = useState(false);
  const [inviteError, setInviteError] = useState<string | null>(null);
  const [createdLink, setCreatedLink] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  // Role update state
  const [roleBusy, setRoleBusy] = useState(false);
  const [roleNote, setRoleNote] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    if (!token) return;
    try {
      const [uRes, iRes] = await Promise.all([
        api.listAdminUsers(token),
        api.listAdminInvites(token),
      ]);
      setUsers(uRes.items || []);
      setInvites(iRes.items || []);
      if (!selectedId && uRes.items?.length) setSelectedId(uRes.items[0].employee_id);
    } catch {
      // handled softly
    }
  }, [token, selectedId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const depts = useMemo(() => {
    const s = new Set(users.map((u) => u.department));
    return ['All', ...Array.from(s)];
  }, [users]);

  const filtered = useMemo(() => {
    return users.filter((u) => {
      if (deptFilter !== 'All' && u.department !== deptFilter) return false;
      if (search.trim()) {
        const q = search.toLowerCase();
        return (
          u.employee_id.toLowerCase().includes(q) ||
          u.name.toLowerCase().includes(q) ||
          u.work_email.toLowerCase().includes(q)
        );
      }
      return true;
    });
  }, [users, deptFilter, search]);

  const selected = users.find((u) => u.employee_id === selectedId) || filtered[0] || null;
  const openTicketsSum = users.reduce((acc, u) => acc + Number(u.open_tickets || 0), 0);
  const pendingInvites = invites.filter((i) => !i.used_at && !i.revoked_at && new Date(i.expires_at) > new Date());

  const handleCreateInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !inviteEmail.trim()) return;
    setInviteBusy(true);
    setInviteError(null);
    setCreatedLink(null);
    setCopied(false);
    try {
      const res = await api.createAdminInvite(token, {
        email: inviteEmail.trim(),
        role: inviteRole,
        expires_hours: inviteHours,
      });
      const fullUrl = `${window.location.origin}${res.invite_path}`;
      setCreatedLink(fullUrl);
      setInviteEmail('');
      await loadAll();
    } catch (err) {
      setInviteError(err instanceof Error ? err.message : 'Unable to create invite.');
    } finally {
      setInviteBusy(false);
    }
  };

  const handleCopy = async () => {
    if (!createdLink) return;
    await navigator.clipboard.writeText(createdLink).catch(() => {});
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  };

  const handleRevoke = async (inviteId: string) => {
    if (!token) return;
    try {
      await api.revokeAdminInvite(token, inviteId);
      await loadAll();
    } catch {
      // ignore
    }
  };

  const handleRoleChange = async (empId: string, newRole: 'employee' | 'hr_admin' | 'it_admin') => {
    if (!token) return;
    setRoleBusy(true);
    setRoleNote(null);
    try {
      await api.updateEmployeeRole(token, empId, newRole);
      setRoleNote(`Updated ${empId} role to ${newRole.replace('_', ' ')}.`);
      await loadAll();
    } catch (err) {
      setRoleNote(err instanceof Error ? err.message : 'Role update failed.');
    } finally {
      setRoleBusy(false);
    }
  };

  const rightPanel = (
    <div className="p-5 flex flex-col justify-between h-full gap-4">
      <div className="space-y-5">
        <div className="flex items-center justify-between">
          <h2 className="text-[15px] font-bold text-[#0b0b10]">Employee record</h2>
          {selected && (
            <span className="font-mono text-[12px] font-bold text-[#c80f72]">
              {selected.employee_id}
            </span>
          )}
        </div>

        {selected ? (
          <>
            <div className="p-4 rounded-2xl bg-white border border-[#ececf3] space-y-1">
              <div className="text-[15px] font-extrabold text-[#0b0b10]">{selected.name}</div>
              <div className="text-[12.5px] text-[#5d5d6b]">
                {selected.designation} · {selected.department}
              </div>
              <div className="text-[12px] text-[#7c7c8d] break-all">{selected.work_email}</div>
            </div>

            <div className="p-4 rounded-2xl bg-white border border-[#ececf3] space-y-2.5 text-[12.5px]">
              <label htmlFor="emp-role-select" className="block text-[10.5px] font-bold uppercase tracking-[0.1em] text-[#7c7c8d]">
                Access Role
              </label>
              <select
                id="emp-role-select"
                name="role"
                disabled={roleBusy || selected.employee_id === session?.employee_id}
                value={selected.role}
                onChange={(e) =>
                  void handleRoleChange(
                    selected.employee_id,
                    e.target.value as 'employee' | 'hr_admin' | 'it_admin',
                  )
                }
                className="w-full h-9 px-3 rounded-xl border border-[#e1e1eb] bg-[#fafafe] text-[12.5px] font-semibold disabled:opacity-60"
              >
                <option value="employee">Employee</option>
                <option value="hr_admin">HR Admin</option>
                <option value="it_admin">IT Admin</option>
              </select>
              {selected.employee_id === session?.employee_id && (
                <div className="text-[11px] text-[#7c7c8d]">You cannot demote your own active session.</div>
              )}
              {roleNote && (
                <div className="text-[11.5px] font-semibold text-[#047857]">{roleNote}</div>
              )}
            </div>

            <div className="p-4 rounded-2xl bg-white border border-[#ececf3] space-y-2.5 text-[12.5px]">
              <div className="text-[10.5px] font-bold uppercase tracking-[0.1em] text-[#7c7c8d]">
                Leave balances (PostgreSQL)
              </div>
              <div className="flex justify-between">
                <span className="text-[#5d5d6b]">Annual remaining</span>
                <span className="font-bold text-[#0b0b10]">
                  {selected.annual_leave_remaining} days
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#5d5d6b]">Annual used</span>
                <span className="font-bold text-[#0b0b10]">{selected.annual_leave_used} days</span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#5d5d6b]">Open tickets</span>
                <span className="font-bold text-[#0b0b10]">{selected.open_tickets}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#5d5d6b]">Location</span>
                <span className="font-semibold text-[#0b0b10]">{selected.work_location}</span>
              </div>
            </div>

            <div className="p-4 rounded-2xl bg-white border border-[#ececf3] text-[12px] space-y-1">
              <div className="text-[10.5px] font-bold uppercase tracking-[0.1em] text-[#7c7c8d]">
                Last login
              </div>
              <div className="font-mono text-[#047857]">
                {selected.last_login ? new Date(selected.last_login).toLocaleString() : 'Never logged in'}
              </div>
            </div>
          </>
        ) : (
          <div className="text-[12.5px] text-[#7c7c8d]">Select an employee to view their record.</div>
        )}
      </div>

      <button
        type="button"
        onClick={() => navigate('/admin/tickets')}
        className="w-full h-10 rounded-xl border border-[#e1e1eb] bg-white hover:bg-[#f6f6fa] text-[13px] font-semibold flex items-center justify-center gap-2 text-[#0b0b10]"
      >
        <Ticket className="w-4 h-4" />
        Open ticket queue
      </button>
    </div>
  );

  return (
    <WorkspaceLayout
      variant="admin"
      title="Employee directory"
      subtitle="PostgreSQL employee records, role access, and one-time admin invites"
      headerRight={
        <button
          type="button"
          onClick={() => {
            setCreatedLink(null);
            setInviteError(null);
            setInviteOpen(true);
          }}
          className="h-9 px-4 rounded-xl bg-[#c80f72] hover:bg-[#b00d64] text-white text-[13px] font-semibold inline-flex items-center gap-1.5"
        >
          <UserPlus className="w-4 h-4" />
          Invite Admin
        </button>
      }
      rightPanel={rightPanel}
      bodyClassName="p-6 md:p-8"
    >
      <div className="max-w-5xl space-y-6">
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div className="bg-white rounded-2xl border border-[#ececf3] p-5">
            <div className="text-[12px] font-medium text-[#6d6d7c]">Active employees</div>
            <div className="text-[30px] font-extrabold tracking-[-0.04em] mt-1">{users.length}</div>
            <div className="text-[11.5px] font-semibold text-[#10b981] mt-1.5">Synced from PostgreSQL</div>
          </div>
          <div className="bg-white rounded-2xl border border-[#ececf3] p-5">
            <div className="text-[12px] font-medium text-[#6d6d7c]">Pending admin invites</div>
            <div className="text-[30px] font-extrabold tracking-[-0.04em] mt-1">{pendingInvites.length}</div>
            <div className="text-[11.5px] font-semibold text-[#c80f72] mt-1.5">Single-use · expiring</div>
          </div>
          <div className="bg-white rounded-2xl border border-[#ececf3] p-5">
            <div className="text-[12px] font-medium text-[#6d6d7c]">Open tickets across org</div>
            <div className="text-[30px] font-extrabold tracking-[-0.04em] mt-1">{openTicketsSum}</div>
            <div className="text-[11.5px] font-semibold text-[#6d6d7c] mt-1.5">HR &amp; IT queues</div>
          </div>
        </div>

        <div className="bg-white rounded-3xl border border-[#ececf3] overflow-hidden shadow-[0_2px_10px_rgba(12,12,16,0.03)]">
          <div className="p-4 border-b border-[#ececf3] flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-1.5">
              {depts.map((d) => (
                <button
                  key={d}
                  type="button"
                  onClick={() => setDeptFilter(d)}
                  className={`px-3.5 py-1.5 rounded-full text-[12px] font-semibold ${
                    deptFilter === d
                      ? 'bg-[#0b0b10] text-white'
                      : 'border border-[#e5e5ef] text-[#5d5d6b] hover:bg-[#f6f6fa]'
                  }`}
                >
                  {d === 'All' ? `All (${users.length})` : d}
                </button>
              ))}
            </div>
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-[#8c8c9e] absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                id="emp-search"
                name="search"
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search name or ID..."
                className="h-9 pl-8 pr-3 rounded-xl border border-[#e1e1eb] text-[12.5px] outline-none focus:border-[#c80f72]/60"
              />
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead className="bg-[#fafafe] text-[10.5px] uppercase tracking-[0.08em] text-[#7c7c8d]">
                <tr>
                  <th className="px-5 py-3 font-semibold">ID</th>
                  <th className="px-5 py-3 font-semibold">Employee</th>
                  <th className="px-5 py-3 font-semibold">Department</th>
                  <th className="px-5 py-3 font-semibold">Annual left</th>
                  <th className="px-5 py-3 font-semibold">Access</th>
                  <th className="px-5 py-3 font-semibold text-right">Record</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#f1f1f7]">
                {filtered.map((u) => (
                  <tr
                    key={u.employee_id}
                    onClick={() => {
                      setSelectedId(u.employee_id);
                      setRoleNote(null);
                    }}
                    className={`cursor-pointer ${
                      selected?.employee_id === u.employee_id ? 'bg-[#fdf2f8]/60' : 'hover:bg-[#fafafe]'
                    }`}
                  >
                    <td className="px-5 py-3 font-mono font-bold text-[#0b0b10]">{u.employee_id}</td>
                    <td className="px-5 py-3">
                      <div className="font-bold text-[#0b0b10]">{u.name}</div>
                      <div className="text-[11.5px] text-[#7c7c8d]">{u.work_email}</div>
                    </td>
                    <td className="px-5 py-3 text-[#4b4b5c]">{u.department}</td>
                    <td className="px-5 py-3 font-semibold text-[#0b0b10]">
                      {u.annual_leave_remaining} days
                    </td>
                    <td className="px-5 py-3">
                      <span
                        className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold ${
                          u.role === 'hr_admin'
                            ? 'bg-[#fce7f3] text-[#9d174d]'
                            : u.role === 'it_admin'
                              ? 'bg-[#ede9fe] text-[#6d28d9]'
                              : 'bg-[#f1f1f7] text-[#4b4b5c]'
                        }`}
                      >
                        {u.role === 'hr_admin'
                          ? 'HR Admin'
                          : u.role === 'it_admin'
                            ? 'IT Admin'
                            : 'Employee'}
                      </span>
                    </td>
                    <td className="px-5 py-3 text-right">
                      <span className="text-[#c80f72] font-semibold text-[12px]">View</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* Admin Invite Audit Table */}
        <div className="bg-white rounded-3xl border border-[#ececf3] overflow-hidden shadow-[0_2px_10px_rgba(12,12,16,0.03)]">
          <div className="px-6 py-4 border-b border-[#ececf3] flex items-center justify-between">
            <div>
              <h2 className="text-[15.5px] font-extrabold text-[#0b0b10]">Admin invitations</h2>
              <p className="text-[12px] text-[#6d6d7c]">
                Hashed, single-use, expiring invite links — no shared static admin password or code.
              </p>
            </div>
            <span className="text-[11.5px] font-mono text-[#6d6d7c]">{invites.length} total</span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[12.5px]">
              <thead className="bg-[#fafafe] text-[10.5px] uppercase tracking-[0.08em] text-[#7c7c8d]">
                <tr>
                  <th className="px-5 py-3 font-semibold">Email</th>
                  <th className="px-5 py-3 font-semibold">Role</th>
                  <th className="px-5 py-3 font-semibold">Invited by</th>
                  <th className="px-5 py-3 font-semibold">Expires</th>
                  <th className="px-5 py-3 font-semibold">Status</th>
                  <th className="px-5 py-3 font-semibold text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#f1f1f7]">
                {invites.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-5 py-7 text-center text-[#7d7d8e]">
                      No admin invitations created yet. Click <strong>Invite Admin</strong> above to generate a one-time link.
                    </td>
                  </tr>
                ) : (
                  invites.map((inv) => {
                    const expired = new Date(inv.expires_at) <= new Date();
                    const statusText = inv.used_at
                      ? 'Accepted'
                      : inv.revoked_at
                        ? 'Revoked'
                        : expired
                          ? 'Expired'
                          : 'Pending';
                    const isPending = statusText === 'Pending';
                    return (
                      <tr key={inv.invite_id} className="hover:bg-[#fafafe]">
                        <td className="px-5 py-3 font-semibold text-[#0b0b10]">{inv.email}</td>
                        <td className="px-5 py-3">
                          <span
                            className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${
                              inv.role === 'hr_admin'
                                ? 'bg-[#fce7f3] text-[#9d174d]'
                                : 'bg-[#ede9fe] text-[#6d28d9]'
                            }`}
                          >
                            {inv.role === 'hr_admin' ? 'HR Admin' : 'IT Admin'}
                          </span>
                        </td>
                        <td className="px-5 py-3 text-[#5d5d6b]">
                          {inv.invited_by_name || inv.invited_by}
                        </td>
                        <td className="px-5 py-3 font-mono text-[11.5px] text-[#6d6d7c]">
                          {new Date(inv.expires_at).toLocaleString()}
                        </td>
                        <td className="px-5 py-3">
                          <span
                            className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold ${
                              statusText === 'Accepted'
                                ? 'bg-[#d1fae5] text-[#065f46]'
                                : statusText === 'Pending'
                                  ? 'bg-[#fef3c7] text-[#92400e]'
                                  : 'bg-[#f1f1f7] text-[#6d6d7c]'
                            }`}
                          >
                            {statusText}
                          </span>
                        </td>
                        <td className="px-5 py-3 text-right">
                          {isPending ? (
                            <button
                              type="button"
                              onClick={() => void handleRevoke(inv.invite_id)}
                              className="text-rose-600 hover:text-rose-800 font-semibold text-[12px]"
                            >
                              Revoke
                            </button>
                          ) : (
                            <span className="text-[#a1a1b2]">—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* Invite Admin Modal */}
      {inviteOpen && (
        <div className="fixed inset-0 z-50 bg-[#0b0b10]/45 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-md bg-white rounded-3xl p-6 shadow-2xl space-y-5 relative">
            <button
              type="button"
              onClick={() => setInviteOpen(false)}
              className="absolute top-5 right-5 p-1.5 rounded-lg hover:bg-[#f3f3fa] text-[#7c7c8d]"
            >
              <X className="w-4 h-4" />
            </button>

            <div className="flex items-center gap-3">
              <div className="w-11 h-11 rounded-2xl bg-[#fdf2f8] text-[#c80f72] flex items-center justify-center shrink-0">
                <MailPlus className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-[18px] font-extrabold text-[#0b0b10]">Invite Administrator</h3>
                <p className="text-[12.5px] text-[#6d6d7c]">
                  Generates a hashed, single-use, expiring link.
                </p>
              </div>
            </div>

            {inviteError && (
              <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs">
                {inviteError}
              </div>
            )}

            {createdLink ? (
              <div className="space-y-4">
                <div className="p-4 rounded-2xl bg-[#ecfdf5] border border-[#a7f3d0] text-[12.5px] text-[#065f46] space-y-2">
                  <div className="font-bold">One-time invite link created!</div>
                  <p className="text-[11.5px] opacity-90">
                    Copy and share this link securely with the invitee. For security, it will <strong>not</strong> be shown again.
                  </p>
                  <div className="p-2.5 rounded-xl bg-white border border-[#a7f3d0] font-mono text-[11px] break-all text-[#0b0b10]">
                    {createdLink}
                  </div>
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setInviteOpen(false)}
                    className="px-4 py-2 rounded-xl border border-[#e2e2ec] text-[13px] font-semibold text-[#4b4b5c]"
                  >
                    Done
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleCopy()}
                    className="px-4 py-2 rounded-xl bg-[#0b0b10] hover:bg-[#1e1e28] text-white text-[13px] font-semibold inline-flex items-center gap-1.5"
                  >
                    {copied ? <Check className="w-4 h-4 text-[#34d399]" /> : <Copy className="w-4 h-4" />}
                    {copied ? 'Copied!' : 'Copy link'}
                  </button>
                </div>
              </div>
            ) : (
              <form onSubmit={handleCreateInvite} className="space-y-4">
                <div>
                  <label htmlFor="inv-email" className="block text-[12px] font-semibold text-[#4b4b5c] mb-1">
                    Work email
                  </label>
                  <input
                    id="inv-email"
                    name="invite_email"
                    type="email"
                    required
                    value={inviteEmail}
                    onChange={(e) => setInviteEmail(e.target.value)}
                    placeholder="colleague@company.com"
                    className="w-full px-3.5 py-2.5 rounded-xl border border-[#e1e1eb] text-[13.5px] outline-none focus:border-[#c80f72]"
                  />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="inv-role" className="block text-[12px] font-semibold text-[#4b4b5c] mb-1">
                      Admin role
                    </label>
                    <select
                      id="inv-role"
                      name="invite_role"
                      value={inviteRole}
                      onChange={(e) => setInviteRole(e.target.value as 'hr_admin' | 'it_admin')}
                      className="w-full h-10 px-3 rounded-xl border border-[#e1e1eb] bg-white text-[13px]"
                    >
                      <option value="hr_admin">HR Admin</option>
                      <option value="it_admin">IT Admin</option>
                    </select>
                  </div>
                  <div>
                    <label htmlFor="inv-exp" className="block text-[12px] font-semibold text-[#4b4b5c] mb-1">
                      Expires in
                    </label>
                    <select
                      id="inv-exp"
                      name="invite_hours"
                      value={inviteHours}
                      onChange={(e) => setInviteHours(Number(e.target.value))}
                      className="w-full h-10 px-3 rounded-xl border border-[#e1e1eb] bg-white text-[13px]"
                    >
                      <option value={24}>24 hours</option>
                      <option value={48}>48 hours</option>
                      <option value={72}>72 hours</option>
                    </select>
                  </div>
                </div>
                <div className="flex justify-end gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => setInviteOpen(false)}
                    className="px-4 py-2 rounded-xl border border-[#e2e2ec] text-[13px] font-semibold text-[#4b4b5c]"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={inviteBusy}
                    className="px-4 py-2 rounded-xl bg-[#c80f72] hover:bg-[#b00d64] text-white text-[13px] font-semibold disabled:opacity-50"
                  >
                    {inviteBusy ? 'Generating...' : 'Generate invite link'}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}
    </WorkspaceLayout>
  );
};
