import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  ArrowUp,
  CheckCircle2,
  Database,
  ExternalLink,
  FileText,
  GitBranch,
  Lock,
  Mic,
  Paperclip,
  ShieldCheck,
  Sparkles,
  Square,
  Ticket,
} from 'lucide-react';
import { WorkspaceLayout } from '../../components/WorkspaceLayout';
import { useAuth } from '../../context/AuthContext';
import { api, Citation, TicketDraft, TicketRecord } from '../../lib/api';

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  statusText?: string;
  origin?: string;
  sources?: Citation[];
  tools?: { name: string; status: string }[];
  routeTrace?: string[];
  ttftMs?: number;
  totalMs?: number;
  ticket?: TicketRecord;
  pendingDraft?: TicketDraft;
  retracted?: boolean;
  offerTicket?: boolean;
  streaming?: boolean;
}

const STARTER_PROMPTS = [
  "What's the annual leave policy — and can I carry unused days forward?",
  'How many leave days do I have left?',
  'Show my leave history',
  'How do I configure the company VPN?',
];

function newThreadId(): string {
  return `web-${Math.random().toString(36).slice(2, 10)}`;
}

export const AssistantPage: React.FC = () => {
  const { session, token } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [threadId, setThreadId] = useState<string>(newThreadId);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [docCount, setDocCount] = useState<number>(5);
  const [activeDraftBusy, setActiveDraftBusy] = useState(false);
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);

  const mediaRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!token) return;
    api
      .listDocuments(token)
      .then((r) => setDocCount(r.items.length))
      .catch(() => {});
  }, [token]);

  useEffect(() => {
    if ((location.state as { reset?: number } | null)?.reset) {
      setMessages([]);
      setThreadId(newThreadId());
      setInput('');
    }
  }, [location.state]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const lastAssistant = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i--) {
      if (messages[i].role === 'assistant') return messages[i];
    }
    return null;
  }, [messages]);

  const handleReset = useCallback(() => {
    setMessages([]);
    setThreadId(newThreadId());
    setInput('');
  }, []);

  const runStream = useCallback(
    async (payload: {
      message?: string;
      resume?: { draft_id: string; action: 'confirm' | 'cancel'; draft_hash?: string };
      displayText?: string;
    }) => {
      if (!token || busy) return;
      setBusy(true);

      const userText = payload.displayText ?? payload.message;
      const aId = `a-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;

      setMessages((prev) => [
        ...prev,
        ...(userText ? [{ id: `u-${Date.now()}`, role: 'user' as const, text: userText }] : []),
        {
          id: aId,
          role: 'assistant',
          text: '',
          statusText: 'Checking security guardrails...',
          sources: [],
          tools: [],
          routeTrace: [],
          streaming: true,
        },
      ]);

      try {
        await api.streamChat(
          token,
          {
            message: payload.message,
            thread_id: threadId,
            input_mode: 'text',
            resume: payload.resume,
          },
          (event, data) => {
            setMessages((prev) =>
              prev.map((m) => {
                if (m.id !== aId) return m;
                if (event === 'meta' && typeof data.thread_id === 'string') {
                  setThreadId(data.thread_id);
                  return m;
                }
                if (event === 'status') {
                  return { ...m, statusText: String(data.text || '') };
                }
                if (event === 'tool') {
                  const name = String(data.name || 'tool');
                  const status = String(data.status || 'running');
                  const next = [...(m.tools || [])];
                  const idx = next.findIndex((t) => t.name === name);
                  if (idx >= 0) next[idx] = { name, status };
                  else next.push({ name, status });
                  return { ...m, tools: next };
                }
                if (event === 'token') {
                  return { ...m, statusText: undefined, text: m.text + String(data.text || '') };
                }
                if (event === 'message') {
                  return {
                    ...m,
                    statusText: undefined,
                    text: String(data.text || ''),
                    origin: String(data.origin || 'application'),
                  };
                }
                if (event === 'retract') {
                  return {
                    ...m,
                    text: String(data.text || ''),
                    retracted: true,
                  };
                }
                if (event === 'source') {
                  const cite = data as unknown as Citation;
                  const existing = m.sources || [];
                  const dup = existing.some(
                    (s) => s.doc === cite.doc && String(s.page) === String(cite.page) && s.section === cite.section,
                  );
                  return dup ? m : { ...m, sources: [...existing, cite] };
                }
                if (event === 'ticket_draft') {
                  const draft = (data.draft || data) as TicketDraft;
                  return {
                    ...m,
                    statusText: undefined,
                    text:
                      m.text ||
                      'I prepared a support ticket draft based on your request. Please review the details below and confirm before I create it in monday.com.',
                    pendingDraft: draft,
                  };
                }
                if (event === 'ticket') {
                  return { ...m, ticket: data as unknown as TicketRecord };
                }
                if (event === 'usage') {
                  return {
                    ...m,
                    ttftMs: typeof data.ttft_ms === 'number' ? data.ttft_ms : m.ttftMs,
                    totalMs: typeof data.total_ms === 'number' ? data.total_ms : m.totalMs,
                    routeTrace: Array.isArray(data.route_trace)
                      ? (data.route_trace as string[])
                      : m.routeTrace,
                  };
                }
                if (event === 'error') {
                  return {
                    ...m,
                    statusText: undefined,
                    text: String(data.message || 'Unable to complete response.'),
                    streaming: false,
                  };
                }
                if (event === 'done') {
                  return {
                    ...m,
                    statusText: undefined,
                    streaming: false,
                    origin: (data.origin as string) || m.origin,
                    offerTicket: Boolean(data.offer_ticket),
                    routeTrace: Array.isArray(data.route_trace)
                      ? (data.route_trace as string[])
                      : m.routeTrace,
                  };
                }
                return m;
              }),
            );
          },
        );
      } catch (err) {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === aId
              ? {
                  ...m,
                  streaming: false,
                  statusText: undefined,
                  text: err instanceof Error ? err.message : 'Connection error.',
                }
              : m,
          ),
        );
      } finally {
        setBusy(false);
      }
    },
    [token, busy, threadId],
  );

  const handleSend = (text?: string) => {
    const q = (text ?? input).trim();
    if (!q || busy) return;
    setInput('');
    void runStream({ message: q });
  };

  const handleDraftDecision = async (msgId: string, draft: TicketDraft, action: 'confirm' | 'cancel') => {
    setActiveDraftBusy(true);
    setMessages((prev) =>
      prev.map((m) => (m.id === msgId ? { ...m, pendingDraft: undefined } : m)),
    );
    await runStream({
      resume: { draft_id: draft.draft_id, action, draft_hash: draft.draft_hash },
      displayText: action === 'confirm' ? 'Confirm & create ticket' : 'Cancel ticket draft',
    });
    setActiveDraftBusy(false);
  };

  const toggleMic = async () => {
    if (!token) return;
    if (recording && mediaRef.current) {
      mediaRef.current.stop();
      setRecording(false);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mr = new MediaRecorder(stream);
      chunksRef.current = [];
      mr.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };
      mr.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunksRef.current, { type: mr.mimeType || 'audio/webm' });
        if (blob.size < 300) return;
        setTranscribing(true);
        try {
          const res = await api.transcribe(token, blob, 'assistant.webm');
          if (res.transcript?.trim()) {
            void runStream({ message: res.transcript.trim() });
          }
        } catch (err) {
          setMessages((prev) => [
            ...prev,
            {
              id: `e-${Date.now()}`,
              role: 'assistant',
              text: err instanceof Error ? `Voice error: ${err.message}` : 'Transcription failed.',
            },
          ]);
        } finally {
          setTranscribing(false);
        }
      };
      mr.start();
      mediaRef.current = mr;
      setRecording(true);
    } catch {
      setMessages((prev) => [
        ...prev,
        {
          id: `mic-${Date.now()}`,
          role: 'assistant',
          text: 'Microphone access was denied. Please allow microphone permissions in your browser.',
        },
      ]);
    }
  };

  const trace = lastAssistant?.routeTrace || [];
  const usedMcp = trace.some((t) => t.includes('mcp')) || (lastAssistant?.tools?.length ?? 0) > 0;
  const usedRag = trace.some((t) => t.includes('rag')) || (lastAssistant?.sources?.length ?? 0) > 0;
  const blocked = trace.includes('refuse');

  const rightPanel = (
    <div className="p-5 space-y-6">
      <div className="flex items-center justify-between">
        <h2 className="text-[15px] font-bold text-[#0b0b10]">How Ally answered</h2>
        <span className="px-2.5 py-0.5 rounded-full bg-[#f1f1f7] text-[11px] font-semibold text-[#5d5d6b]">
          Last answer
        </span>
      </div>

      {/* Pipeline Steps */}
      <div className="space-y-4">
        {[
          {
            icon: CheckCircle2,
            title: 'Input guardrail',
            desc: blocked ? 'Safety rule triggered' : 'No prompt injection detected',
          },
          {
            icon: CheckCircle2,
            title: 'Domain check',
            desc: blocked ? 'Refused outside HR/IT scope' : 'HR / IT · in scope',
          },
          {
            icon: GitBranch,
            title: 'Router',
            desc: usedMcp
              ? 'Employee-specific → MCP tool'
              : usedRag
                ? 'Policy query → Qdrant RAG'
                : trace.some((t) => t.includes('ticket'))
                  ? 'Support request → Ticket flow'
                  : 'Waiting for query',
          },
          {
            icon: Lock,
            title: 'Authorization',
            desc: `Scoped to ${session?.employee_id || 'SSO'} from JWT session`,
          },
          {
            icon: Database,
            title: usedMcp ? 'MCP tool call' : 'Retrieval / tool',
            desc: usedMcp
              ? `Parameterized read: ${lastAssistant?.tools?.map((t) => t.name).join(', ') || 'PostgreSQL'}`
              : usedRag
                ? `${lastAssistant?.sources?.length || 0} cited passages retrieved`
                : 'No DB query executed',
          },
          {
            icon: ShieldCheck,
            title: 'Output guardrail',
            desc: lastAssistant?.retracted
              ? 'Response redacted for safety'
              : 'Verified · PII-checked',
          },
        ].map((step) => {
          const Icon = step.icon;
          return (
            <div key={step.title} className="flex items-start gap-3">
              <div className="w-7 h-7 rounded-full bg-[#fdf2f8] text-[#c80f72] flex items-center justify-center shrink-0 mt-0.5">
                <Icon className="w-3.5 h-3.5" />
              </div>
              <div className="min-w-0">
                <div className="text-[13px] font-semibold text-[#0b0b10] leading-tight">
                  {step.title}
                </div>
                <div className="text-[12px] text-[#6d6d7c] leading-snug mt-0.5">{step.desc}</div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Sources */}
      <div className="pt-4 border-t border-[#ececf3] space-y-3">
        <div className="text-[14px] font-bold text-[#0b0b10]">Sources</div>
        {lastAssistant?.sources && lastAssistant.sources.length > 0 ? (
          lastAssistant.sources.map((s, idx) => (
            <div
              key={`${s.doc}-${idx}`}
              className="p-3 rounded-xl bg-white border border-[#ececf3] shadow-[0_1px_2px_rgba(0,0,0,0.02)]"
            >
              <div className="text-[12.5px] font-bold text-[#0b0b10] truncate">{s.doc}</div>
              <div className="text-[11.5px] text-[#6d6d7c] mt-0.5">
                {s.section || 'Policy section'} · Page {s.page ?? '1'}
                {typeof s.score === 'number' ? ` · ${s.score.toFixed(2)} match` : ''}
              </div>
            </div>
          ))
        ) : usedMcp ? (
          <div className="p-3 rounded-xl bg-[#f5f5fa] border border-[#e5e5ef] font-mono text-[11px] text-[#454554]">
            <div className="font-semibold text-[#0b0b10] mb-0.5">PostgreSQL · v_my_*</div>
            <div>Scoped via MCP JWT · read-only</div>
          </div>
        ) : (
          <p className="text-[12px] text-[#858596]">
            Ask a policy question or leave-balance query to inspect cited documents or MCP tool traces.
          </p>
        )}
      </div>

      {lastAssistant?.totalMs && (
        <div className="pt-3 border-t border-[#ececf3] text-[11.5px] text-[#6d6d7c] flex items-center justify-between">
          <span>{lastAssistant.ttftMs ? `TTFT ${Math.round(lastAssistant.ttftMs)} ms` : 'Verified'}</span>
          <span className="font-semibold text-[#0b0b10]">
            Total {(lastAssistant.totalMs / 1000).toFixed(2)}s
          </span>
        </div>
      )}
    </div>
  );

  return (
    <WorkspaceLayout
      variant="employee"
      title="Assistant"
      subtitle={`HR & IT help, grounded in ${docCount} indexed policy documents`}
      onPrimaryAction={handleReset}
      rightPanel={rightPanel}
      bodyClassName="flex flex-col"
    >
      {/* Messages Scroll Area */}
      <div className="flex-1 overflow-y-auto px-6 md:px-10 py-6 space-y-6">
        {messages.length === 0 && (
          <div className="max-w-2xl mx-auto pt-8 text-center">
            <div className="w-12 h-12 rounded-2xl bg-[#0b0b10] text-[#34d399] flex items-center justify-center mx-auto mb-4 shadow-lg">
              <Sparkles className="w-6 h-6" />
            </div>
            <h2 className="text-[22px] font-extrabold tracking-tight mb-2">
              How can I help you today, {session?.name?.split(' ')[0] || 'there'}?
            </h2>
            <p className="text-[13.5px] text-[#6d6d7c] mb-7">
              Ask about company policies (RAG), your personal leave balance (MCP), IT troubleshooting,
              or create a real monday.com support ticket.
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-left">
              {STARTER_PROMPTS.map((q) => (
                <button
                  key={q}
                  type="button"
                  onClick={() => handleSend(q)}
                  className="p-4 rounded-2xl border border-[#e7e7f0] bg-[#fafafe] hover:bg-white hover:border-[#e5389e]/50 hover:shadow-sm transition-all text-[13px] font-medium text-[#22222c]"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m) => (
          <div
            key={m.id}
            className={`max-w-3xl mx-auto flex gap-3.5 ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}
          >
            {m.role === 'assistant' && (
              <div className="w-9 h-9 rounded-xl bg-[#0c0c10] text-[#34d399] flex items-center justify-center shrink-0 mt-0.5 shadow-sm">
                <ShieldCheck className="w-4 h-4" />
              </div>
            )}

            <div className={m.role === 'user' ? 'max-w-[78%]' : 'flex-1 min-w-0 space-y-3'}>
              {m.role === 'user' ? (
                <div className="px-5 py-3 rounded-[22px] rounded-tr-md bg-gradient-to-r from-[#c80f72] to-[#db1e84] text-white text-[14px] font-medium shadow-sm leading-relaxed">
                  {m.text}
                </div>
              ) : (
                <>
                  {/* Routing / Tool Badges */}
                  <div className="flex flex-wrap items-center gap-2">
                    {m.statusText && (
                      <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-[#f3f3fa] border border-[#e5e5f0] text-[11.5px] font-medium text-[#4a4a5a]">
                        <span className="w-1.5 h-1.5 rounded-full bg-[#e5389e] animate-pulse" />
                        {m.statusText}
                      </span>
                    )}
                    {m.sources && m.sources.length > 0 && (
                      <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[#f5f5fa] border border-[#e7e7f0] text-[11.5px] font-medium text-[#4b4b5c]">
                        <GitBranch className="w-3 h-3 text-[#c80f72]" />
                        Routed to policy search · {m.sources.length} passages
                        {m.totalMs ? ` · ${(m.totalMs / 1000).toFixed(1)}s` : ''}
                      </span>
                    )}
                    {m.tools?.map((t) => (
                      <span
                        key={t.name}
                        className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-[#fafafe] border border-[#e5e5f0] text-[11.5px] font-mono text-[#2e2e3b]"
                      >
                        <Database className="w-3 h-3 text-[#c80f72]" />
                        {t.name}
                        <span className="text-[#6d6d7c] font-sans">MCP · read-only</span>
                        <span className="px-1.5 py-0.5 rounded bg-[#fdf2f8] text-[#b80c68] font-sans font-semibold text-[10px]">
                          {t.status === 'ok' ? 'Done' : t.status}
                        </span>
                      </span>
                    ))}
                  </div>

                  {/* Main Text */}
                  {m.text && (
                    <div className="text-[14.5px] leading-[1.65] text-[#1a1a24] whitespace-pre-wrap">
                      {m.text}
                    </div>
                  )}

                  {/* Source Match Cards */}
                  {m.sources && m.sources.length > 0 && (
                    <div className="space-y-2 pt-1">
                      {m.sources.slice(0, 3).map((s, i) => (
                        <div
                          key={`${s.doc}-${i}`}
                          className="flex items-center justify-between gap-4 p-3.5 rounded-2xl bg-white border border-[#e7e7f2] shadow-[0_2px_8px_rgba(12,12,16,0.03)]"
                        >
                          <div className="flex items-center gap-3 min-w-0">
                            <div className="w-9 h-9 rounded-xl bg-[#fff1f2] text-[#e11d48] flex items-center justify-center shrink-0">
                              <FileText className="w-4 h-4" />
                            </div>
                            <div className="min-w-0">
                              <div className="text-[13px] font-bold text-[#0b0b10] truncate">
                                {s.doc}
                              </div>
                              <div className="text-[11.5px] text-[#6d6d7c] truncate">
                                Page {s.page ?? '1'} · {s.section || 'Policy section'}
                              </div>
                            </div>
                          </div>
                          {typeof s.score === 'number' && (
                            <span className="shrink-0 px-2.5 py-1 rounded-full bg-[#fdf2f8] text-[#b80c68] text-[11px] font-semibold">
                              {s.score.toFixed(2)} match
                            </span>
                          )}
                        </div>
                      ))}
                    </div>
                  )}

                  {/* Ticket Draft Confirmation Card */}
                  {m.pendingDraft && (
                    <div className="p-5 rounded-2xl bg-white border border-[#e7e7f2] shadow-md space-y-4 max-w-md">
                      <div className="flex items-center gap-3">
                        <div className="w-10 h-10 rounded-xl bg-[#f3e8ff] text-[#7e22ce] flex items-center justify-center">
                          <Ticket className="w-5 h-5" />
                        </div>
                        <div>
                          <div className="text-[15px] font-bold text-[#0b0b10]">
                            Create {m.pendingDraft.category} support ticket?
                          </div>
                          <div className="text-[12px] text-[#6d6d7c]">
                            Ally prepared this from your conversation.
                          </div>
                        </div>
                      </div>
                      <div className="p-3.5 rounded-xl bg-[#f7f7fb] text-[12.5px] space-y-1.5">
                        <div className="flex justify-between gap-3">
                          <span className="text-[#6d6d7c]">Employee</span>
                          <span className="font-semibold text-[#0b0b10]">
                            {session?.name} · {session?.employee_id}
                          </span>
                        </div>
                        <div className="flex justify-between gap-3">
                          <span className="text-[#6d6d7c]">Category</span>
                          <span className="font-semibold text-[#0b0b10]">
                            {m.pendingDraft.category}
                          </span>
                        </div>
                        <div className="flex justify-between gap-3">
                          <span className="text-[#6d6d7c]">Priority</span>
                          <span className="font-semibold capitalize text-[#0b0b10]">
                            {m.pendingDraft.priority}
                          </span>
                        </div>
                        <div className="pt-1 border-t border-[#e5e5ef]">
                          <div className="text-[#6d6d7c] text-[11px] mb-0.5">Summary</div>
                          <div className="font-semibold text-[#0b0b10]">
                            {m.pendingDraft.summary}
                          </div>
                        </div>
                      </div>
                      <div className="flex items-center justify-end gap-2">
                        <button
                          type="button"
                          disabled={activeDraftBusy}
                          onClick={() => handleDraftDecision(m.id, m.pendingDraft!, 'cancel')}
                          className="px-4 py-2 rounded-xl border border-[#e2e2ec] text-[13px] font-semibold text-[#3c3c4c] hover:bg-[#f6f6fa]"
                        >
                          Cancel
                        </button>
                        <button
                          type="button"
                          disabled={activeDraftBusy}
                          onClick={() => handleDraftDecision(m.id, m.pendingDraft!, 'confirm')}
                          className="px-4 py-2 rounded-xl bg-[#c80f72] hover:bg-[#b00d64] text-white text-[13px] font-semibold"
                        >
                          ✓ Create ticket
                        </button>
                      </div>
                      <div className="text-[11px] text-[#6d6d7c] flex items-center gap-1.5">
                        <ShieldCheck className="w-3.5 h-3.5" />
                        Tickets are only created after you confirm.
                      </div>
                    </div>
                  )}

                  {/* Created Ticket Card */}
                  {m.ticket && (
                    <div className="p-4 rounded-2xl bg-[#ecfdf5] border border-[#a7f3d0] flex items-center justify-between gap-4 max-w-lg">
                      <div>
                        <div className="text-[13px] font-bold text-[#065f46]">
                          Ticket created · {m.ticket.ticket_id}
                        </div>
                        <div className="text-[12px] text-[#047857]">
                          {m.ticket.summary}
                          {m.ticket.monday_item_id ? ` · monday.com #${m.ticket.monday_item_id}` : ''}
                        </div>
                      </div>
                      {m.ticket.monday_url && (
                        <a
                          href={m.ticket.monday_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#059669] text-white text-[12px] font-semibold hover:bg-[#047857] shrink-0"
                        >
                          Open <ExternalLink className="w-3.5 h-3.5" />
                        </a>
                      )}
                    </div>
                  )}

                  {/* Quick-action follow-ups */}
                  {!m.streaming && m.tools && m.tools.length > 0 && (
                    <div className="flex flex-wrap gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => navigate('/app/leave')}
                        className="px-3 py-1.5 rounded-full border border-[#f5d0e6] bg-[#fdf2f8] text-[#b80c68] text-[12px] font-semibold hover:bg-[#fce7f3]"
                      >
                        View My leave
                      </button>
                      <button
                        type="button"
                        onClick={() => handleSend('Show my leave history')}
                        className="px-3 py-1.5 rounded-full border border-[#e5e5f0] bg-white text-[#3b3b4b] text-[12px] font-medium hover:bg-[#f6f6fa]"
                      >
                        Show my leave history
                      </button>
                      <button
                        type="button"
                        onClick={() => handleSend('I want to raise an IT support ticket')}
                        className="px-3 py-1.5 rounded-full border border-[#e5e5f0] bg-white text-[#3b3b4b] text-[12px] font-medium hover:bg-[#f6f6fa]"
                      >
                        Create an IT ticket
                      </button>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        ))}
        <div ref={endRef} />
      </div>

      {/* Bottom Composer */}
      <div className="shrink-0 px-6 md:px-10 pt-2 pb-4 bg-white">
        <div className="max-w-3xl mx-auto">
          <div className="flex items-center gap-2 px-3 py-2 rounded-full border border-[#dedee9] bg-white shadow-[0_6px_24px_rgba(12,12,16,0.06)] focus-within:border-[#c80f72]/60 transition-colors">
            <button
              type="button"
              onClick={() => navigate('/app/tickets')}
              title="Support tickets"
              className="w-9 h-9 rounded-full flex items-center justify-center text-[#7c7c8d] hover:bg-[#f4f4fa]"
            >
              <Paperclip className="w-4 h-4" />
            </button>
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  handleSend();
                }
              }}
              placeholder={
                recording
                  ? 'Listening... click stop when finished'
                  : transcribing
                    ? 'Transcribing speech...'
                    : 'Ask about policies, your leave, or IT help...'
              }
              className="flex-1 bg-transparent outline-none text-[14px] text-[#0b0b10] placeholder:text-[#8c8c9e]"
            />
            <button
              type="button"
              onClick={toggleMic}
              disabled={busy || transcribing}
              title={recording ? 'Stop recording' : 'Voice input'}
              className={`w-9 h-9 rounded-full flex items-center justify-center transition-colors ${
                recording
                  ? 'bg-rose-600 text-white animate-pulse'
                  : 'bg-[#fdf2f8] text-[#c80f72] hover:bg-[#fce7f3]'
              }`}
            >
              {recording ? <Square className="w-3.5 h-3.5 fill-current" /> : <Mic className="w-4 h-4" />}
            </button>
            <button
              type="button"
              onClick={() => handleSend()}
              disabled={busy || !input.trim()}
              title="Send message"
              className="w-9 h-9 rounded-full bg-[#c80f72] hover:bg-[#b00d64] disabled:opacity-40 text-white flex items-center justify-center transition-colors"
            >
              <ArrowUp className="w-4 h-4" />
            </button>
          </div>
          <div className="text-center text-[11px] text-[#858596] mt-2">
            Ally cites its sources and only shows your own data. Always check important decisions with HR.
          </div>
        </div>
      </div>
    </WorkspaceLayout>
  );
};
