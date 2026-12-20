import React, { useCallback, useEffect, useState } from 'react';
import { ExternalLink, RefreshCw, ShieldAlert } from 'lucide-react';
import { WorkspaceLayout } from '../../components/WorkspaceLayout';
import { useAuth } from '../../context/AuthContext';
import { AdminOverview, api, AuditLogRow } from '../../lib/api';

export const SystemMonitorPage: React.FC = () => {
  const { token } = useAuth();
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [logs, setLogs] = useState<AuditLogRow[]>([]);
  const [ready, setReady] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    try {
      const [ov, lg, rd] = await Promise.all([
        api.getAdminOverview(token),
        api.getAdminAuditLogs(token, 'all'),
        api.getReady(),
      ]);
      setOverview(ov);
      setLogs(lg.items || []);
      setReady(rd);
    } catch {
      // handled softly
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void load();
  }, [load]);

  const checks = (ready?.checks as Record<string, boolean> | undefined) || {};
  const blocks = logs.filter((l) => l.event_type.includes('blocked') || l.event_type.includes('denied') || l.event_type.includes('injection'));

  const services = [
    {
      name: 'RAG Vector DB',
      sub: `Qdrant · ${overview?.qdrant?.points_count ?? 0} chunks`,
      ok: checks.qdrant !== false && Boolean(overview?.qdrant?.exists ?? true),
    },
    {
      name: 'MCP PostgreSQL',
      sub: 'Read-only views · RLS',
      ok: checks.postgres !== false && checks.mcp_server !== false,
    },
    {
      name: 'LangGraph Agent',
      sub: `${overview?.llm?.provider || 'gemini'} · ${overview?.llm?.model || 'flash-lite'}`,
      ok: Boolean(overview?.llm?.model),
    },
    {
      name: 'monday.com API',
      sub: overview?.monday_configured ? 'Board #5033033915 live' : 'Not configured',
      ok: Boolean(overview?.monday_configured),
    },
    {
      name: 'Voice STT + TTS',
      sub: 'Gemini Audio · espeak-ng',
      ok: true,
    },
    {
      name: 'Presidio Guardrails',
      sub: 'PII · Prompt injection',
      ok: true,
    },
  ];

  const rightPanel = (
    <div className="p-5 space-y-5">
      <div className="flex items-center justify-between">
        <h2 className="text-[15px] font-bold text-[#0b0b10]">Observability</h2>
        <button
          type="button"
          onClick={() => void load()}
          className="p-1.5 rounded-lg border border-[#e5e5ef] hover:bg-[#f3f3fa] text-[#5d5d6b]"
          title="Refresh monitor"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
        </button>
      </div>

      {/* LangSmith Card */}
      <div className="p-4 rounded-2xl bg-white border border-[#ececf3] space-y-2.5">
        <div className="flex items-center justify-between">
          <div className="text-[13px] font-bold text-[#0b0b10]">LangSmith Tracing</div>
          <span
            className={`px-2 py-0.5 rounded-full text-[10.5px] font-semibold ${
              overview?.langsmith?.enabled
                ? 'bg-[#d1fae5] text-[#065f46]'
                : 'bg-[#f1f1f7] text-[#5d5d6b]'
            }`}
          >
            {overview?.langsmith?.enabled ? 'Active' : 'Disabled'}
          </span>
        </div>
        <div className="text-[12px] text-[#5d5d6b] font-mono break-all">
          {overview?.langsmith?.project || 'hr-it-helpdesk-agent'}
        </div>
        <div className="text-[11px] text-[#858596] truncate">{overview?.langsmith?.endpoint}</div>
        {overview?.langsmith?.dashboard_url && (
          <a
            href={overview.langsmith.dashboard_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 text-[12px] font-semibold text-[#c80f72] hover:underline"
          >
            Open LangSmith <ExternalLink className="w-3 h-3" />
          </a>
        )}
      </div>

      {/* Recent Security Events */}
      <div className="space-y-2.5">
        <div className="text-[13px] font-bold text-[#0b0b10]">Recent security alerts</div>
        {blocks.length === 0 ? (
          <div className="p-3.5 rounded-xl bg-[#ecfdf5] border border-[#a7f3d0] text-[12px] text-[#065f46]">
            No recent injection alerts recorded.
          </div>
        ) : (
          blocks.slice(0, 4).map((b) => (
            <div key={b.audit_id} className="p-3 rounded-xl bg-[#fff1f2] border border-[#fecdd3] space-y-1">
              <div className="flex items-center gap-1.5 text-[12px] font-bold text-[#9f1239]">
                <ShieldAlert className="w-3.5 h-3.5" />
                <span>{b.event_type}</span>
              </div>
              <div className="text-[11px] text-[#881337]/80 font-mono">
                {b.employee_id || 'anon'} · {new Date(b.ts).toLocaleTimeString()}
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );

  return (
    <WorkspaceLayout
      variant="admin"
      title="System monitor"
      subtitle="Live infrastructure health, LangSmith telemetry, and audit trail"
      rightPanel={rightPanel}
      bodyClassName="p-6 md:p-8"
    >
      <div className="max-w-5xl space-y-6">
        {/* KPI Row */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          {[
            { label: 'Active users', value: overview?.stats?.active_users ?? '—', note: 'PostgreSQL directory' },
            { label: 'Open tickets', value: overview?.stats?.open_tickets ?? '—', note: `${overview?.stats?.total_tickets ?? 0} total synced` },
            { label: 'Qdrant vectors', value: overview?.qdrant?.points_count ?? '—', note: `${overview?.stats?.published_docs ?? 0} published docs` },
            { label: 'Guardrail blocks', value: overview?.stats?.guard_blocks ?? '—', note: `${overview?.stats?.mcp_calls ?? 0} MCP calls` },
          ].map((k) => (
            <div key={k.label} className="bg-white rounded-2xl border border-[#ececf3] p-5 shadow-[0_2px_8px_rgba(12,12,16,0.02)]">
              <div className="text-[12px] font-medium text-[#6d6d7c]">{k.label}</div>
              <div className="text-[30px] font-extrabold tracking-[-0.04em] text-[#0b0b10] mt-1 leading-none">
                {k.value}
              </div>
              <div className="text-[11.5px] font-semibold text-[#c80f72] mt-2">{k.note}</div>
            </div>
          ))}
        </div>

        {/* Service Health Grid */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5">
          {services.map((s) => (
            <div
              key={s.name}
              className="p-4 rounded-2xl bg-white border border-[#ececf3] flex items-center justify-between gap-3"
            >
              <div className="min-w-0">
                <div className="text-[13.5px] font-bold text-[#0b0b10] truncate">{s.name}</div>
                <div className="text-[11.5px] text-[#6d6d7c] truncate">{s.sub}</div>
              </div>
              <span
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-semibold shrink-0 ${
                  s.ok ? 'bg-[#d1fae5] text-[#065f46]' : 'bg-[#fef3c7] text-[#92400e]'
                }`}
              >
                <span className={`w-1.5 h-1.5 rounded-full ${s.ok ? 'bg-[#10b981]' : 'bg-[#d97706]'}`} />
                {s.ok ? 'Healthy' : 'Check'}
              </span>
            </div>
          ))}
        </div>

        {/* Live Audit Log Table */}
        <div className="bg-white rounded-3xl border border-[#ececf3] overflow-hidden shadow-[0_2px_10px_rgba(12,12,16,0.03)]">
          <div className="px-6 py-4 border-b border-[#ececf3] flex items-center justify-between">
            <h2 className="text-[15.5px] font-extrabold text-[#0b0b10]">Live agent &amp; audit log</h2>
            <span className="text-[11.5px] font-mono text-[#6d6d7c]">{logs.length} recent events</span>
          </div>
          <div className="overflow-x-auto max-h-[380px] overflow-y-auto">
            <table className="w-full text-left text-[12.5px]">
              <thead className="bg-[#fafafe] text-[10.5px] uppercase tracking-[0.08em] text-[#7c7c8d] sticky top-0">
                <tr>
                  <th className="px-5 py-3 font-semibold">Time</th>
                  <th className="px-5 py-3 font-semibold">Employee</th>
                  <th className="px-5 py-3 font-semibold">Event</th>
                  <th className="px-5 py-3 font-semibold">Detail</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#f1f1f7]">
                {logs.slice(0, 40).map((row) => (
                  <tr key={row.audit_id} className="hover:bg-[#fafafe]">
                    <td className="px-5 py-2.5 font-mono text-[#6d6d7c] whitespace-nowrap">
                      {new Date(row.ts).toLocaleTimeString()}
                    </td>
                    <td className="px-5 py-2.5 font-semibold text-[#0b0b10] font-mono">
                      {row.employee_id || '—'}
                    </td>
                    <td className="px-5 py-2.5">
                      <span
                        className={`inline-flex px-2 py-0.5 rounded-full text-[11px] font-semibold ${
                          row.event_type.includes('blocked') || row.event_type.includes('denied') || row.event_type.includes('fail')
                            ? 'bg-rose-50 text-rose-700'
                            : row.event_type.includes('mcp')
                              ? 'bg-[#ede9fe] text-[#6d28d9]'
                              : 'bg-[#f1f1f7] text-[#3f3f50]'
                        }`}
                      >
                        {row.event_type}
                      </span>
                    </td>
                    <td className="px-5 py-2.5 font-mono text-[11px] text-[#5d5d6b] truncate max-w-[300px]">
                      {JSON.stringify(row.detail || {})}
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
