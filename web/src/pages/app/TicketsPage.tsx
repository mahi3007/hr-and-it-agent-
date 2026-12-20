import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { ExternalLink, Laptop, Plus, RefreshCw, Search, ShieldCheck, X } from 'lucide-react';
import { WorkspaceLayout } from '../../components/WorkspaceLayout';
import { useAuth } from '../../context/AuthContext';
import { api, TicketDraft, TicketRecord } from '../../lib/api';

function statusStyle(status: string): string {
  const s = status.toLowerCase();
  if (s === 'resolved' || s === 'closed') return 'bg-[#d1fae5] text-[#065f46]';
  if (s === 'in_progress') return 'bg-[#ede9fe] text-[#6d28d9]';
  if (s === 'pending_sync') return 'bg-[#fef3c7] text-[#92400e]';
  return 'bg-[#fef3c7] text-[#92400e]';
}

function statusLabel(status: string): string {
  const s = status.toLowerCase();
  if (s === 'in_progress') return 'In progress';
  if (s === 'pending_sync') return 'Pending sync';
  if (s === 'resolved') return '✓ Resolved';
  if (s === 'closed') return 'Closed';
  return 'Open';
}

export const TicketsPage: React.FC = () => {
  const { session, token } = useAuth();
  const [tickets, setTickets] = useState<TicketRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<'all' | 'open' | 'in_progress' | 'resolved'>('all');
  const [search, setSearch] = useState('');
  const [refreshingId, setRefreshingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // New ticket modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [issueText, setIssueText] = useState('');
  const [issueCategory, setIssueCategory] = useState<'IT' | 'HR'>('IT');
  const [draft, setDraft] = useState<TicketDraft | null>(null);
  const [modalBusy, setModalBusy] = useState(false);
  const [modalError, setModalError] = useState<string | null>(null);

  const loadTickets = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    try {
      const res = await api.listTickets(token);
      setTickets(res.items || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load tickets.');
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void loadTickets();
  }, [loadTickets]);

  const counts = useMemo(() => {
    const open = tickets.filter((t) => ['open', 'pending_sync'].includes(t.status.toLowerCase())).length;
    const prog = tickets.filter((t) => t.status.toLowerCase() === 'in_progress').length;
    const res = tickets.filter((t) => ['resolved', 'closed'].includes(t.status.toLowerCase())).length;
    return { all: tickets.length, open, prog, res };
  }, [tickets]);

  const filtered = useMemo(() => {
    return tickets.filter((t) => {
      const s = t.status.toLowerCase();
      if (filter === 'open' && !['open', 'pending_sync'].includes(s)) return false;
      if (filter === 'in_progress' && s !== 'in_progress') return false;
      if (filter === 'resolved' && !['resolved', 'closed'].includes(s)) return false;
      if (search.trim()) {
        const q = search.toLowerCase();
        return (
          t.ticket_id.toLowerCase().includes(q) ||
          t.summary.toLowerCase().includes(q) ||
          t.category.toLowerCase().includes(q)
        );
      }
      return true;
    });
  }, [tickets, filter, search]);

  const handleRefresh = async (ticketId: string) => {
    if (!token) return;
    setRefreshingId(ticketId);
    try {
      await api.refreshTicketStatus(token, ticketId);
      await loadTickets();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Refresh failed.');
    } finally {
      setRefreshingId(null);
    }
  };

  const handlePrepareDraft = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !issueText.trim()) return;
    setModalBusy(true);
    setModalError(null);
    try {
      const res = await api.chatSync(token, {
        message: `Create a ${issueCategory} support ticket: ${issueText.trim()}`,
      });
      if (res.pending_action?.draft_id) {
        setDraft(res.pending_action as TicketDraft);
      } else {
        setModalError(
          res.answer || 'Please provide a more specific HR or IT issue description to prepare a ticket draft.',
        );
      }
    } catch (err) {
      setModalError(err instanceof Error ? err.message : 'Could not prepare ticket draft.');
    } finally {
      setModalBusy(false);
    }
  };

  const handleConfirmDraft = async () => {
    if (!token || !draft) return;
    setModalBusy(true);
    setModalError(null);
    try {
      await api.confirmDraft(token, draft.draft_id);
      setDraft(null);
      setIssueText('');
      setModalOpen(false);
      await loadTickets();
    } catch (err) {
      setModalError(err instanceof Error ? err.message : 'Failed to create ticket.');
    } finally {
      setModalBusy(false);
    }
  };

  const handleCancelDraft = async () => {
    if (token && draft) {
      await api.cancelDraft(token, draft.draft_id).catch(() => {});
    }
    setDraft(null);
    setModalOpen(false);
    setModalError(null);
  };

  return (
    <WorkspaceLayout
      variant="employee"
      title="Tickets"
      subtitle="Track IT and HR requests · synced with monday.com"
      bodyClassName="p-6 md:p-8"
    >
      {error && (
        <div className="mb-4 p-3.5 rounded-2xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">
          {error}
        </div>
      )}

      <div className="max-w-5xl space-y-5">
        {/* Toolbar */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="inline-flex items-center p-1 rounded-full bg-[#f1f1f7] gap-1">
            {[
              { id: 'all', label: `All ${counts.all}` },
              { id: 'open', label: `Open ${counts.open}` },
              { id: 'in_progress', label: `In progress ${counts.prog}` },
              { id: 'resolved', label: `Resolved ${counts.res}` },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setFilter(tab.id as typeof filter)}
                className={`px-3.5 py-1.5 rounded-full text-[12.5px] font-semibold transition-colors ${
                  filter === tab.id
                    ? 'bg-[#c80f72] text-white shadow-sm'
                    : 'text-[#5d5d6b] hover:text-[#0b0b10]'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2.5">
            <div className="relative">
              <Search className="w-4 h-4 text-[#8c8c9e] absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search tickets"
                className="h-9 pl-9 pr-3 rounded-xl border border-[#e1e1eb] bg-white text-[13px] outline-none focus:border-[#c80f72]/60"
              />
            </div>
            <button
              type="button"
              onClick={() => {
                setDraft(null);
                setModalError(null);
                setModalOpen(true);
              }}
              className="h-9 px-4 rounded-xl bg-[#c80f72] hover:bg-[#b00d64] text-white text-[13px] font-semibold inline-flex items-center gap-1.5"
            >
              <Plus className="w-4 h-4" />
              New ticket
            </button>
          </div>
        </div>

        {/* Table */}
        <div className="bg-white rounded-3xl border border-[#ececf3] overflow-hidden shadow-[0_2px_10px_rgba(12,12,16,0.03)]">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13.5px]">
              <thead className="bg-[#fafafe] text-[11px] uppercase tracking-[0.08em] text-[#7c7c8d]">
                <tr>
                  <th className="px-6 py-3 font-semibold">Ticket</th>
                  <th className="px-6 py-3 font-semibold">Summary</th>
                  <th className="px-6 py-3 font-semibold">Category</th>
                  <th className="px-6 py-3 font-semibold">Status</th>
                  <th className="px-6 py-3 font-semibold">Created</th>
                  <th className="px-6 py-3 font-semibold text-right">monday.com</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#f1f1f7]">
                {loading ? (
                  <tr>
                    <td colSpan={6} className="px-6 py-10 text-center text-[#7d7d8e]">
                      Loading your support tickets...
                    </td>
                  </tr>
                ) : filtered.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-6 py-10 text-center text-[#7d7d8e]">
                      No tickets match this filter yet.
                    </td>
                  </tr>
                ) : (
                  filtered.map((t) => (
                    <tr key={t.ticket_id} className="hover:bg-[#fafafe]">
                      <td
                        className="px-6 py-3.5 font-bold text-[#0b0b10] font-mono text-[12px] whitespace-nowrap"
                        title={t.ticket_id}
                      >
                        {t.ticket_id.length > 12 ? t.ticket_id.slice(0, 8) : t.ticket_id}
                      </td>
                      <td className="px-6 py-3.5 font-medium text-[#1a1a24]">{t.summary}</td>
                      <td className="px-6 py-3.5">
                        <span
                          className={`inline-flex px-2.5 py-0.5 rounded-full text-[11.5px] font-semibold ${
                            t.category.toUpperCase() === 'HR'
                              ? 'bg-[#fce7f3] text-[#9d174d]'
                              : 'bg-[#ede9fe] text-[#6d28d9]'
                          }`}
                        >
                          {t.category}
                        </span>
                      </td>
                      <td className="px-6 py-3.5">
                        <span className={`inline-flex px-2.5 py-0.5 rounded-full text-[11.5px] font-semibold ${statusStyle(t.status)}`}>
                          {statusLabel(t.status)}
                        </span>
                      </td>
                      <td className="px-6 py-3.5 text-[#6d6d7c] text-[12.5px]">
                        {t.created_at ? new Date(t.created_at).toLocaleDateString() : 'Today'}
                      </td>
                      <td className="px-6 py-3.5 text-right">
                        <div className="inline-flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => handleRefresh(t.ticket_id)}
                            disabled={refreshingId === t.ticket_id}
                            title="Refresh from monday.com"
                            className="p-1.5 rounded-lg border border-[#e5e5ef] hover:bg-[#f3f3fa] text-[#5d5d6b]"
                          >
                            <RefreshCw className={`w-3.5 h-3.5 ${refreshingId === t.ticket_id ? 'animate-spin' : ''}`} />
                          </button>
                          {t.monday_url ? (
                            <a
                              href={t.monday_url}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#fdf2f8] text-[#b80c68] text-[12px] font-semibold hover:bg-[#fce7f3]"
                            >
                              #{t.monday_item_id || 'Open'}
                              <ExternalLink className="w-3 h-3" />
                            </a>
                          ) : (
                            <span className="text-[11.5px] text-[#8c8c9e]">Local</span>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* Confirmation / Create Modal matching Ally mockup */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 bg-[#0b0b10]/45 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-md bg-white rounded-3xl p-6 shadow-2xl space-y-5 relative">
            <button
              type="button"
              onClick={handleCancelDraft}
              className="absolute top-5 right-5 p-1.5 rounded-lg hover:bg-[#f3f3fa] text-[#7c7c8d]"
            >
              <X className="w-4 h-4" />
            </button>

            <div className="flex items-center gap-3">
              <div className="w-11 h-11 rounded-2xl bg-[#f3e8ff] text-[#7e22ce] flex items-center justify-center shrink-0">
                <Laptop className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-[18px] font-extrabold text-[#0b0b10]">
                  {draft ? `Create an ${draft.category} support ticket?` : 'New support ticket'}
                </h3>
                <p className="text-[12.5px] text-[#6d6d7c]">
                  {draft
                    ? 'Ally prepared this from your request.'
                    : 'Describe your HR or IT issue and confirm before creation.'}
                </p>
              </div>
            </div>

            {modalError && (
              <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs">
                {modalError}
              </div>
            )}

            {!draft ? (
              <form onSubmit={handlePrepareDraft} className="space-y-4">
                <div>
                  <label className="block text-[12px] font-semibold text-[#4b4b5c] mb-1.5">
                    Department
                  </label>
                  <div className="grid grid-cols-2 gap-2">
                    {(['IT', 'HR'] as const).map((cat) => (
                      <button
                        key={cat}
                        type="button"
                        onClick={() => setIssueCategory(cat)}
                        className={`py-2 rounded-xl border text-[13px] font-semibold ${
                          issueCategory === cat
                            ? 'border-[#c80f72] bg-[#fdf2f8] text-[#b80c68]'
                            : 'border-[#e2e2ec] text-[#5d5d6b]'
                        }`}
                      >
                        {cat} Support
                      </button>
                    ))}
                  </div>
                </div>
                <div>
                  <label className="block text-[12px] font-semibold text-[#4b4b5c] mb-1.5">
                    Issue description
                  </label>
                  <textarea
                    required
                    rows={3}
                    value={issueText}
                    onChange={(e) => setIssueText(e.target.value)}
                    placeholder="e.g. Laptop keyboard keys stopped working after update"
                    className="w-full px-3.5 py-2.5 rounded-xl border border-[#e1e1eb] text-[13.5px] outline-none focus:border-[#c80f72]"
                  />
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={handleCancelDraft}
                    className="px-4 py-2 rounded-xl border border-[#e2e2ec] text-[13px] font-semibold text-[#4b4b5c]"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={modalBusy}
                    className="px-4 py-2 rounded-xl bg-[#c80f72] hover:bg-[#b00d64] text-white text-[13px] font-semibold disabled:opacity-50"
                  >
                    {modalBusy ? 'Drafting...' : 'Review ticket'}
                  </button>
                </div>
              </form>
            ) : (
              <>
                <div className="p-4 rounded-2xl bg-[#f7f7fb] border border-[#ececf3] text-[13px] space-y-2">
                  <div className="flex justify-between gap-4">
                    <span className="text-[#6d6d7c]">Employee</span>
                    <span className="font-semibold text-[#0b0b10]">
                      {session?.name} · {session?.employee_id}
                    </span>
                  </div>
                  <div className="flex justify-between gap-4">
                    <span className="text-[#6d6d7c]">Category</span>
                    <span className="font-semibold text-[#0b0b10]">{draft.category}</span>
                  </div>
                  <div className="flex justify-between gap-4">
                    <span className="text-[#6d6d7c]">Priority</span>
                    <span className="font-semibold capitalize text-[#0b0b10]">{draft.priority}</span>
                  </div>
                  <div className="pt-2 border-t border-[#e5e5ef]">
                    <div className="text-[#6d6d7c] text-[11.5px]">Description</div>
                    <div className="font-semibold text-[#0b0b10] mt-0.5">{draft.summary}</div>
                  </div>
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    disabled={modalBusy}
                    onClick={handleCancelDraft}
                    className="px-4 py-2 rounded-xl border border-[#e2e2ec] text-[13px] font-semibold text-[#4b4b5c]"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={modalBusy}
                    onClick={handleConfirmDraft}
                    className="px-4 py-2 rounded-xl bg-[#c80f72] hover:bg-[#b00d64] text-white text-[13px] font-semibold disabled:opacity-50"
                  >
                    {modalBusy ? 'Creating...' : '✓ Create ticket'}
                  </button>
                </div>
              </>
            )}

            <div className="text-[11.5px] text-[#6d6d7c] flex items-center gap-1.5 pt-1">
              <ShieldCheck className="w-3.5 h-3.5 text-[#5d5d6b]" />
              Tickets are only created on monday.com after you confirm.
            </div>
          </div>
        </div>
      )}
    </WorkspaceLayout>
  );
};
