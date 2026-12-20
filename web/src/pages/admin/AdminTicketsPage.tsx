import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { ExternalLink, Search } from 'lucide-react';
import { WorkspaceLayout } from '../../components/WorkspaceLayout';
import { useAuth } from '../../context/AuthContext';
import { api, TicketRecord } from '../../lib/api';

export const AdminTicketsPage: React.FC = () => {
  const { token } = useAuth();
  const [tickets, setTickets] = useState<TicketRecord[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [catFilter, setCatFilter] = useState<'All' | 'IT' | 'HR'>('All');
  const [search, setSearch] = useState('');
  const [nextStatus, setNextStatus] = useState('in_progress');
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!token) return;
    try {
      const res = await api.listAdminTickets(token);
      setTickets(res.items || []);
      if (!selectedId && res.items?.length) {
        setSelectedId(res.items[0].ticket_id);
        setNextStatus(res.items[0].status);
      }
    } catch {
      // ignore
    }
  }, [token, selectedId]);

  useEffect(() => {
    void load();
  }, [load]);

  const filtered = useMemo(() => {
    return tickets.filter((t) => {
      if (catFilter !== 'All' && t.category.toUpperCase() !== catFilter) return false;
      if (search.trim()) {
        const q = search.toLowerCase();
        return (
          t.ticket_id.toLowerCase().includes(q) ||
          t.summary.toLowerCase().includes(q) ||
          (t.employee_name || '').toLowerCase().includes(q)
        );
      }
      return true;
    });
  }, [tickets, catFilter, search]);

  const selected = tickets.find((t) => t.ticket_id === selectedId) || filtered[0] || null;

  useEffect(() => {
    if (selected) setNextStatus(selected.status);
  }, [selected]);

  const openCount = tickets.filter((t) => ['open', 'pending_sync'].includes(t.status.toLowerCase())).length;
  const resolvedCount = tickets.filter((t) => ['resolved', 'closed'].includes(t.status.toLowerCase())).length;

  const handleUpdate = async () => {
    if (!token || !selected) return;
    setSaving(true);
    setFeedback(null);
    try {
      await api.updateAdminTicket(token, selected.ticket_id, nextStatus, note);
      setNote('');
      setFeedback(`Updated ${selected.ticket_id} → ${nextStatus}.`);
      await load();
    } catch (err) {
      setFeedback(err instanceof Error ? err.message : 'Update failed.');
    } finally {
      setSaving(false);
    }
  };

  const rightPanel = (
    <div className="p-5 flex flex-col justify-between h-full gap-4">
      <div className="space-y-4">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-[15px] font-bold text-[#0b0b10] whitespace-nowrap">Ticket triage</h2>
          {selected && (
            <span
              className="font-mono text-[11.5px] font-bold text-[#c80f72] shrink-0"
              title={selected.ticket_id}
            >
              {selected.ticket_id.length > 12 ? selected.ticket_id.slice(0, 8) : selected.ticket_id}
            </span>
          )}
        </div>

        {selected ? (
          <>
            <div className="p-4 rounded-2xl bg-white border border-[#ececf3] space-y-2 text-[12.5px]">
              <div className="font-bold text-[14px] text-[#0b0b10] leading-snug">{selected.summary}</div>
              <div className="text-[#5d5d6b]">
                {selected.employee_name || selected.employee_id} · {selected.department || selected.category}
              </div>
              {selected.description && (
                <div className="pt-2 border-t border-[#f1f1f7] text-[#4b4b5c] leading-relaxed">
                  {selected.description}
                </div>
              )}
              {selected.monday_url && (
                <a
                  href={selected.monday_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 text-[#c80f72] font-semibold text-[12px] pt-1"
                >
                  Open monday.com #{selected.monday_item_id} <ExternalLink className="w-3 h-3" />
                </a>
              )}
            </div>

            <div className="space-y-2">
              <label className="block text-[11.5px] font-bold text-[#4b4b5c]">Update status</label>
              <select
                value={nextStatus}
                onChange={(e) => setNextStatus(e.target.value)}
                className="w-full h-10 px-3 rounded-xl border border-[#e1e1eb] bg-white text-[13px] font-medium"
              >
                <option value="open">Open</option>
                <option value="in_progress">In progress</option>
                <option value="resolved">Resolved</option>
                <option value="closed">Closed</option>
              </select>
            </div>

            <div className="space-y-2">
              <label className="block text-[11.5px] font-bold text-[#4b4b5c]">Resolution note</label>
              <textarea
                rows={3}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Add internal triage or resolution note..."
                className="w-full px-3 py-2 rounded-xl border border-[#e1e1eb] bg-white text-[12.5px] outline-none focus:border-[#c80f72]"
              />
            </div>

            {feedback && (
              <div className="p-2.5 rounded-xl bg-[#ecfdf5] border border-[#a7f3d0] text-[#065f46] text-[12px]">
                {feedback}
              </div>
            )}
          </>
        ) : (
          <div className="text-[12.5px] text-[#7c7c8d]">Select a ticket to triage.</div>
        )}
      </div>

      {selected && (
        <button
          type="button"
          disabled={saving}
          onClick={() => void handleUpdate()}
          className="w-full h-10 rounded-xl bg-[#c80f72] hover:bg-[#b00d64] disabled:opacity-50 text-white text-[13px] font-semibold"
        >
          {saving ? 'Saving...' : 'Update & sync'}
        </button>
      )}
    </div>
  );

  return (
    <WorkspaceLayout
      variant="admin"
      title="Admin tickets"
      subtitle="Shared HR & IT triage queue synced with monday.com"
      headerRight={
        <div className="hidden sm:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-[#ecfdf5] border border-[#a7f3d0] text-[12px] font-semibold text-[#065f46]">
          monday.com board #5033033915
        </div>
      }
      rightPanel={rightPanel}
      bodyClassName="p-6 md:p-8"
    >
      <div className="max-w-5xl space-y-6">
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div className="bg-white rounded-2xl border border-[#ececf3] p-5">
            <div className="text-[12px] font-medium text-[#6d6d7c]">Total tickets</div>
            <div className="text-[30px] font-extrabold tracking-[-0.04em] mt-1">{tickets.length}</div>
          </div>
          <div className="bg-white rounded-2xl border border-[#ececf3] p-5">
            <div className="text-[12px] font-medium text-[#6d6d7c]">Open queue</div>
            <div className="text-[30px] font-extrabold tracking-[-0.04em] mt-1 text-[#c80f72]">{openCount}</div>
          </div>
          <div className="bg-white rounded-2xl border border-[#ececf3] p-5">
            <div className="text-[12px] font-medium text-[#6d6d7c]">Resolved</div>
            <div className="text-[30px] font-extrabold tracking-[-0.04em] mt-1 text-[#10b981]">{resolvedCount}</div>
          </div>
        </div>

        <div className="bg-white rounded-3xl border border-[#ececf3] overflow-hidden shadow-[0_2px_10px_rgba(12,12,16,0.03)]">
          <div className="p-4 border-b border-[#ececf3] flex flex-wrap items-center justify-between gap-3">
            <div className="flex gap-1.5">
              {(['All', 'IT', 'HR'] as const).map((c) => (
                <button
                  key={c}
                  type="button"
                  onClick={() => setCatFilter(c)}
                  className={`px-3.5 py-1.5 rounded-full text-[12px] font-semibold ${
                    catFilter === c
                      ? 'bg-[#0b0b10] text-white'
                      : 'border border-[#e5e5ef] text-[#5d5d6b]'
                  }`}
                >
                  {c}
                </button>
              ))}
            </div>
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-[#8c8c9e] absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search tickets..."
                className="h-9 pl-8 pr-3 rounded-xl border border-[#e1e1eb] text-[12.5px] outline-none focus:border-[#c80f72]/60"
              />
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead className="bg-[#fafafe] text-[10.5px] uppercase tracking-[0.08em] text-[#7c7c8d]">
                <tr>
                  <th className="px-5 py-3 font-semibold">Ticket</th>
                  <th className="px-5 py-3 font-semibold">Employee</th>
                  <th className="px-5 py-3 font-semibold">Summary</th>
                  <th className="px-5 py-3 font-semibold">Category</th>
                  <th className="px-5 py-3 font-semibold">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#f1f1f7]">
                {filtered.map((t) => (
                  <tr
                    key={t.ticket_id}
                    onClick={() => setSelectedId(t.ticket_id)}
                    className={`cursor-pointer ${
                      selected?.ticket_id === t.ticket_id ? 'bg-[#fdf2f8]/60' : 'hover:bg-[#fafafe]'
                    }`}
                  >
                    <td
                      className="px-5 py-3 font-mono font-bold text-[#0b0b10] whitespace-nowrap"
                      title={t.ticket_id}
                    >
                      {t.ticket_id.length > 12 ? t.ticket_id.slice(0, 8) : t.ticket_id}
                    </td>
                    <td className="px-5 py-3">
                      <div className="font-semibold text-[#0b0b10]">{t.employee_name || t.employee_id}</div>
                      <div className="text-[11px] text-[#7c7c8d]">{t.employee_id}</div>
                    </td>
                    <td className="px-5 py-3 text-[#2c2c38] truncate max-w-[260px]">{t.summary}</td>
                    <td className="px-5 py-3">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${
                          t.category.toUpperCase() === 'HR'
                            ? 'bg-[#fce7f3] text-[#9d174d]'
                            : 'bg-[#ede9fe] text-[#6d28d9]'
                        }`}
                      >
                        {t.category}
                      </span>
                    </td>
                    <td className="px-5 py-3 capitalize font-semibold text-[#4b4b5c]">
                      {t.status.replace('_', ' ')}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </WorkspaceLayout>
  );
};
