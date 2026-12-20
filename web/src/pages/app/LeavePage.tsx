import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { WorkspaceLayout } from '../../components/WorkspaceLayout';
import { useAuth } from '../../context/AuthContext';
import { api, LeaveBalance, LeaveHistoryItem } from '../../lib/api';

function formatShortDate(d: string): { mon: string; day: string } {
  const dt = new Date(d);
  if (Number.isNaN(dt.getTime())) return { mon: 'DAT', day: '--' };
  return {
    mon: dt.toLocaleString('en-US', { month: 'short' }).toUpperCase(),
    day: String(dt.getDate()).padStart(2, '0'),
  };
}

export const LeavePage: React.FC = () => {
  const { token } = useAuth();
  const navigate = useNavigate();
  const [balances, setBalances] = useState<LeaveBalance[]>([]);
  const [history, setHistory] = useState<LeaveHistoryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    setLoading(true);
    Promise.all([api.getLeaveBalance(token, 2026), api.getLeaveHistory(token)])
      .then(([b, h]) => {
        setBalances(b.balances || []);
        setHistory(h.items || []);
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Unable to load leave records.'))
      .finally(() => setLoading(false));
  }, [token]);

  const annual = balances.find((b) => b.leave_type.toLowerCase().includes('annual')) || balances[0];
  const sick = balances.find((b) => b.leave_type.toLowerCase().includes('sick'));
  const casual = balances.find((b) => b.leave_type.toLowerCase().includes('casual'));

  const rem = Number(annual?.remaining ?? 0);
  const tot = Math.max(1, Number(annual?.entitled ?? 24) + Number(annual?.carried_forward ?? 0));
  const used = Number(annual?.used ?? 0);
  const pct = Math.min(100, Math.max(0, (rem / tot) * 100));
  const circumference = 2 * Math.PI * 66;
  const dashOffset = circumference * (1 - pct / 100);

  const upcoming = history.filter((h) => h.status.toLowerCase() === 'pending' || new Date(h.start_date) >= new Date('2026-12-01')).slice(0, 3);

  return (
    <WorkspaceLayout
      variant="employee"
      title="My leave"
      subtitle="Live from the HR database · visible only to you"
      bodyClassName="p-6 md:p-8"
    >
      {error && (
        <div className="mb-5 p-4 rounded-2xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">
          {error}
        </div>
      )}

      <div className="max-w-5xl space-y-6">
        <div className="grid grid-cols-1 lg:grid-cols-[1.6fr_1fr] gap-6">
          {/* Annual Leave Card */}
          <div className="bg-white rounded-3xl border border-[#ececf3] p-6 md:p-7 shadow-[0_2px_10px_rgba(12,12,16,0.03)]">
            <h2 className="text-[19px] font-extrabold tracking-tight mb-6">Annual leave 2026</h2>
            {loading ? (
              <div className="py-12 text-center text-sm text-[#7d7d8e]">Loading balances from PostgreSQL...</div>
            ) : (
              <div className="flex flex-col sm:flex-row items-center gap-8">
                {/* Circular Ring */}
                <div className="relative w-40 h-40 shrink-0">
                  <svg viewBox="0 0 160 160" className="w-full h-full -rotate-90">
                    <circle cx="80" cy="80" r="66" fill="none" stroke="#efeef5" strokeWidth="10" />
                    <circle
                      cx="80"
                      cy="80"
                      r="66"
                      fill="none"
                      stroke="#c80f72"
                      strokeWidth="10"
                      strokeLinecap="round"
                      strokeDasharray={circumference}
                      strokeDashoffset={dashOffset}
                      className="transition-all duration-700"
                    />
                  </svg>
                  <div className="absolute inset-0 flex flex-col items-center justify-center">
                    <div className="text-[36px] font-extrabold tracking-[-0.04em] leading-none text-[#0b0b10]">
                      {rem}
                    </div>
                    <div className="text-[12px] text-[#6d6d7c] mt-1">days left</div>
                  </div>
                </div>

                {/* Progress Bars */}
                <div className="flex-1 w-full space-y-5">
                  <div>
                    <div className="flex justify-between text-[13px] mb-1.5">
                      <span className="text-[#5d5d6b]">Annual leave used</span>
                      <span className="font-bold text-[#0b0b10]">
                        {used} of {tot}
                      </span>
                    </div>
                    <div className="h-2 rounded-full bg-[#efeef5] overflow-hidden">
                      <div
                        className="h-full rounded-full bg-[#c80f72]"
                        style={{ width: `${Math.min(100, (used / tot) * 100)}%` }}
                      />
                    </div>
                  </div>

                  {sick && (
                    <div>
                      <div className="flex justify-between text-[13px] mb-1.5">
                        <span className="text-[#5d5d6b]">Sick leave used</span>
                        <span className="font-bold text-[#0b0b10]">
                          {sick.used} of {sick.entitled}
                        </span>
                      </div>
                      <div className="h-2 rounded-full bg-[#efeef5] overflow-hidden">
                        <div
                          className="h-full rounded-full bg-[#7c3aed]"
                          style={{ width: `${Math.min(100, (sick.used / Math.max(1, sick.entitled)) * 100)}%` }}
                        />
                      </div>
                    </div>
                  )}

                  {casual && (
                    <div>
                      <div className="flex justify-between text-[13px] mb-1.5">
                        <span className="text-[#5d5d6b]">Casual leave used</span>
                        <span className="font-bold text-[#0b0b10]">
                          {casual.used} of {casual.entitled}
                        </span>
                      </div>
                      <div className="h-2 rounded-full bg-[#efeef5] overflow-hidden">
                        <div
                          className="h-full rounded-full bg-[#10b981]"
                          style={{ width: `${Math.min(100, (casual.used / Math.max(1, casual.entitled)) * 100)}%` }}
                        />
                      </div>
                    </div>
                  )}

                  <div>
                    <div className="flex justify-between text-[13px] mb-1.5">
                      <span className="text-[#5d5d6b]">Carry-forward included</span>
                      <span className="font-bold text-[#0b0b10]">
                        {annual?.carried_forward ?? 0} of {annual?.carry_forward_max ?? 5}
                      </span>
                    </div>
                    <div className="h-2 rounded-full bg-[#efeef5] overflow-hidden">
                      <div
                        className="h-full rounded-full bg-[#e5389e]"
                        style={{
                          width: `${Math.min(
                            100,
                            ((annual?.carried_forward ?? 0) / Math.max(1, annual?.carry_forward_max ?? 5)) * 100,
                          )}%`,
                        }}
                      />
                    </div>
                  </div>

                  <div className="flex flex-wrap gap-2.5 pt-2">
                    <button
                      type="button"
                      onClick={() => navigate('/app/tickets')}
                      className="px-4 py-2 rounded-xl bg-[#c80f72] hover:bg-[#b00d64] text-white text-[13px] font-semibold"
                    >
                      + Request via ticket
                    </button>
                    <button
                      type="button"
                      onClick={() => navigate('/app/assistant')}
                      className="px-4 py-2 rounded-xl border border-[#e1e1eb] text-[#22222c] hover:bg-[#f6f6fa] text-[13px] font-semibold"
                    >
                      Ask Ally about policy
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Upcoming & Pending */}
          <div className="bg-white rounded-3xl border border-[#ececf3] p-6 shadow-[0_2px_10px_rgba(12,12,16,0.03)]">
            <h2 className="text-[17px] font-extrabold tracking-tight mb-4">Upcoming &amp; pending</h2>
            <div className="space-y-3">
              {upcoming.length === 0 ? (
                <div className="p-5 rounded-2xl bg-[#f7f7fb] text-[13px] text-[#6d6d7c]">
                  No upcoming or pending leave requests.
                </div>
              ) : (
                upcoming.map((item) => {
                  const sd = formatShortDate(item.start_date);
                  const isApproved = item.status.toLowerCase() === 'approved';
                  return (
                    <div
                      key={item.request_id}
                      className="flex items-center gap-3.5 p-3.5 rounded-2xl border border-[#ececf3] bg-[#fafafe]"
                    >
                      <div className="w-11 h-12 rounded-xl bg-white border border-[#e5e5ef] flex flex-col items-center justify-center shrink-0">
                        <span className="text-[9px] font-bold text-[#6d6d7c]">{sd.mon}</span>
                        <span className="text-[15px] font-extrabold leading-none text-[#0b0b10]">
                          {sd.day}
                        </span>
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="text-[13px] font-bold text-[#0b0b10] capitalize truncate">
                          {item.leave_type} · {item.days} day{item.days === 1 ? '' : 's'}
                        </div>
                        <div className="text-[11.5px] text-[#6d6d7c] truncate">
                          {item.start_date} – {item.end_date}
                        </div>
                      </div>
                      <span
                        className={`px-2.5 py-1 rounded-full text-[11px] font-semibold capitalize shrink-0 ${
                          isApproved
                            ? 'bg-[#fdf2f8] text-[#b80c68]'
                            : 'bg-[#fef3c7] text-[#92400e]'
                        }`}
                      >
                        {isApproved ? '✓ Approved' : item.status}
                      </span>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>

        {/* Leave History Table */}
        <div className="bg-white rounded-3xl border border-[#ececf3] overflow-hidden shadow-[0_2px_10px_rgba(12,12,16,0.03)]">
          <div className="px-6 py-4 border-b border-[#ececf3] flex items-center justify-between">
            <h2 className="text-[16px] font-extrabold">Leave history</h2>
            <span className="px-3 py-1 rounded-full bg-[#f3f3f9] font-mono text-[11px] font-semibold text-[#5d5d6b]">
              Read-only · PostgreSQL
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13.5px]">
              <thead className="bg-[#fafafe] text-[11px] uppercase tracking-[0.08em] text-[#7c7c8d]">
                <tr>
                  <th className="px-6 py-3 font-semibold">Type</th>
                  <th className="px-6 py-3 font-semibold">Dates</th>
                  <th className="px-6 py-3 font-semibold">Days</th>
                  <th className="px-6 py-3 font-semibold">Status</th>
                  <th className="px-6 py-3 font-semibold">Reason</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#f1f1f7]">
                {history.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-6 py-8 text-center text-[#7d7d8e]">
                      No leave transactions recorded yet.
                    </td>
                  </tr>
                ) : (
                  history.map((row) => (
                    <tr key={row.request_id} className="hover:bg-[#fafafe]">
                      <td className="px-6 py-3.5 font-semibold capitalize text-[#0b0b10]">
                        {row.leave_type} leave
                      </td>
                      <td className="px-6 py-3.5 text-[#5d5d6b]">
                        {row.start_date} – {row.end_date}
                      </td>
                      <td className="px-6 py-3.5 font-medium text-[#0b0b10]">{row.days}</td>
                      <td className="px-6 py-3.5">
                        <span
                          className={`inline-flex px-2.5 py-0.5 rounded-full text-[11.5px] font-semibold capitalize ${
                            row.status.toLowerCase() === 'approved'
                              ? 'bg-[#fdf2f8] text-[#b80c68]'
                              : row.status.toLowerCase() === 'pending'
                                ? 'bg-[#fef3c7] text-[#92400e]'
                                : 'bg-[#f1f1f7] text-[#5d5d6b]'
                          }`}
                        >
                          {row.status.toLowerCase() === 'approved' ? '✓ Approved' : row.status}
                        </span>
                      </td>
                      <td className="px-6 py-3.5 text-[#6d6d7c] truncate max-w-[240px]">
                        {row.reason || '—'}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </WorkspaceLayout>
  );
};
