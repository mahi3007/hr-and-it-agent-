import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { CheckCircle2, RefreshCw, Search, Trash2, UploadCloud } from 'lucide-react';
import { WorkspaceLayout } from '../../components/WorkspaceLayout';
import { useAuth } from '../../context/AuthContext';
import { AdminOverview, api, PolicyDoc } from '../../lib/api';

export const DocumentsPage: React.FC = () => {
  const { token } = useAuth();
  const [docs, setDocs] = useState<PolicyDoc[]>([]);
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [categoryFilter, setCategoryFilter] = useState<'All' | 'HR' | 'IT'>('All');
  const [search, setSearch] = useState('');

  // Upload state
  const [file, setFile] = useState<File | null>(null);
  const [department, setDepartment] = useState<'HR' | 'IT'>('HR');
  const [audience, setAudience] = useState<'employee' | 'admin'>('employee');
  const [uploading, setUploading] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const load = useCallback(async () => {
    if (!token) return;
    try {
      const [d, ov] = await Promise.all([
        api.listDocuments(token, undefined, true),
        api.getAdminOverview(token),
      ]);
      setDocs(d.items || []);
      setOverview(ov);
      if (!selectedId && d.items?.length) setSelectedId(d.items[0].doc_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load documents.');
    }
  }, [token, selectedId]);

  useEffect(() => {
    void load();
  }, [load]);

  const counts = useMemo(() => {
    const hr = docs.filter((d) => d.category.toUpperCase() === 'HR').length;
    const it = docs.filter((d) => d.category.toUpperCase() === 'IT').length;
    return { all: docs.length, hr, it };
  }, [docs]);

  const filtered = useMemo(() => {
    return docs.filter((d) => {
      if (categoryFilter !== 'All' && d.category.toUpperCase() !== categoryFilter) return false;
      if (search.trim()) {
        const q = search.toLowerCase();
        return d.title.toLowerCase().includes(q) || d.filename.toLowerCase().includes(q);
      }
      return true;
    });
  }, [docs, categoryFilter, search]);

  const selectedDoc = docs.find((d) => d.doc_id === selectedId) || filtered[0] || null;

  const handleIngest = async () => {
    if (!token || !file) return;
    setUploading(true);
    setMessage(null);
    setError(null);
    try {
      const title = file.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ');
      const res = await api.ingestDocument(token, {
        file,
        title,
        category: department,
        version: '1.0',
        effective_date: new Date().toISOString().slice(0, 10),
        audience,
      });
      setFile(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
      setMessage(
        `Ingested "${title}" (${res.chunks} chunks, status: ${res.status}). Select it and click Publish to make it live.`,
      );
      setSelectedId(res.doc_id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Ingestion failed.');
    } finally {
      setUploading(false);
    }
  };

  const handlePublish = async (docId: string) => {
    if (!token) return;
    setError(null);
    setMessage(null);
    try {
      const res = await api.publishDocument(token, docId);
      setMessage(`Published ${res.chunks} vectors to Qdrant.`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Publish failed.');
    }
  };

  const handleDelete = async (docId: string) => {
    if (!token) return;
    if (!window.confirm('Remove this document and its vectors from Qdrant?')) return;
    setError(null);
    try {
      await api.deleteDocument(token, docId);
      setSelectedId(null);
      setMessage('Document removed from index.');
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Delete failed.');
    }
  };

  const rightPanel = (
    <div className="p-5 flex flex-col h-full justify-between gap-4">
      <div className="space-y-5">
        <div className="flex items-center justify-between">
          <h2 className="text-[15px] font-bold text-[#0b0b10]">Vector index</h2>
          <span className="text-[12px] font-semibold text-[#10b981]">
            {overview?.qdrant?.points_count ?? 0} chunks
          </span>
        </div>

        {selectedDoc ? (
          <>
            <div className="p-4 rounded-2xl bg-white border border-[#ececf3] space-y-3">
              <div>
                <div className="text-[10.5px] font-bold uppercase tracking-[0.1em] text-[#7c7c8d]">
                  Selected document
                </div>
                <div className="text-[14px] font-extrabold text-[#0b0b10] mt-1 break-words">
                  {selectedDoc.filename}
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3 text-[12px] pt-2 border-t border-[#f1f1f7]">
                <div>
                  <div className="text-[#7c7c8d]">Effective</div>
                  <div className="font-semibold text-[#0b0b10]">
                    {selectedDoc.effective_date || 'Current'}
                  </div>
                </div>
                <div>
                  <div className="text-[#7c7c8d]">Chunks</div>
                  <div className="font-semibold text-[#0b0b10]">{selectedDoc.chunk_count} ch</div>
                </div>
                <div>
                  <div className="text-[#7c7c8d]">Department</div>
                  <div className="font-semibold text-[#0b0b10]">{selectedDoc.category}</div>
                </div>
                <div>
                  <div className="text-[#7c7c8d]">Access</div>
                  <div className="font-semibold text-[#0b0b10]">
                    {selectedDoc.audience === 'hr_admin'
                      ? 'HR Admin'
                      : selectedDoc.audience === 'it_admin'
                        ? 'IT Admin'
                        : selectedDoc.audience === 'employee'
                          ? 'All staff'
                          : selectedDoc.audience}
                  </div>
                </div>
              </div>
            </div>

            <div className="p-4 rounded-2xl bg-white border border-[#ececf3] space-y-1.5 text-[12px]">
              <div className="text-[10.5px] font-bold uppercase tracking-[0.1em] text-[#7c7c8d]">
                Qdrant Collection
              </div>
              <div className="font-mono text-[#0b0b10]">{overview?.qdrant?.collection || 'helpdesk_policies'}</div>
              <div className="text-[#6d6d7c]">
                {overview?.qdrant?.vector_size || 768}-dim · {overview?.qdrant?.distance || 'Cosine'} ·{' '}
                {overview?.qdrant?.status || 'green'}
              </div>
            </div>
          </>
        ) : (
          <div className="text-[12.5px] text-[#7c7c8d]">Select a document row to inspect vectors.</div>
        )}
      </div>

      {selectedDoc && (
        <div className="space-y-2 pt-4 border-t border-[#ececf3]">
          {selectedDoc.status !== 'published' && (
            <button
              type="button"
              onClick={() => handlePublish(selectedDoc.doc_id)}
              className="w-full h-10 rounded-xl bg-[#c80f72] hover:bg-[#b00d64] text-white text-[13px] font-semibold flex items-center justify-center gap-2"
            >
              <CheckCircle2 className="w-4 h-4" />
              Publish to Qdrant
            </button>
          )}
          <button
            type="button"
            onClick={() => void load()}
            className="w-full h-10 rounded-xl border border-[#e1e1eb] bg-white hover:bg-[#f6f6fa] text-[#0b0b10] text-[13px] font-semibold flex items-center justify-center gap-2"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh index stats
          </button>
          <button
            type="button"
            onClick={() => handleDelete(selectedDoc.doc_id)}
            className="w-full h-10 rounded-xl border border-rose-200 bg-rose-50 hover:bg-rose-100 text-rose-700 text-[13px] font-semibold flex items-center justify-center gap-2"
          >
            <Trash2 className="w-3.5 h-3.5" />
            Remove from index
          </button>
        </div>
      )}
    </div>
  );

  return (
    <WorkspaceLayout
      variant="admin"
      title="Knowledge & documents"
      subtitle="Upload HR and IT policy documents into the RAG vector index"
      onPrimaryAction={() => fileInputRef.current?.click()}
      rightPanel={rightPanel}
      bodyClassName="p-6 md:p-8"
    >
      <div className="max-w-5xl space-y-6">
        {message && (
          <div className="p-3.5 rounded-2xl bg-[#ecfdf5] border border-[#a7f3d0] text-[#065f46] text-sm">
            {message}
          </div>
        )}
        {error && (
          <div className="p-3.5 rounded-2xl bg-rose-50 border border-rose-200 text-rose-700 text-sm">
            {error}
          </div>
        )}

        {/* Upload Card */}
        <div className="bg-white rounded-3xl border border-[#ececf3] p-6 shadow-[0_2px_10px_rgba(12,12,16,0.03)] space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-[16px] font-extrabold text-[#0b0b10]">Upload policy document</h2>
              <p className="text-[12.5px] text-[#6d6d7c]">
                Files are scanned, chunked, embedded with Ollama nomic-embed-text, and indexed into Qdrant.
              </p>
            </div>
            <span className="px-3 py-1 rounded-full bg-[#ecfdf5] text-[#047857] font-mono text-[11px] font-semibold">
              Qdrant · nomic-embed-text
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <label className="flex-1 min-w-[220px] flex items-center gap-3 px-4 py-3 rounded-2xl border border-dashed border-[#d8d8e6] bg-[#fafafe] hover:border-[#c80f72]/60 cursor-pointer transition-colors">
              <div className="w-9 h-9 rounded-xl bg-[#fdf2f8] text-[#c80f72] flex items-center justify-center shrink-0">
                <UploadCloud className="w-4 h-4" />
              </div>
              <div className="min-w-0">
                <div className="text-[13px] font-bold text-[#0b0b10] truncate">
                  {file ? file.name : 'Choose PDF, DOCX, MD, or TXT'}
                </div>
                <div className="text-[11px] text-[#7c7c8d]">Max 25 MB per policy file</div>
              </div>
              <input
                ref={fileInputRef}
                type="file"
                accept=".pdf,.docx,.md,.txt"
                className="hidden"
                onChange={(e) => setFile(e.target.files?.[0] || null)}
              />
            </label>

            <div>
              <div className="text-[10.5px] font-semibold text-[#6d6d7c] mb-1">Department</div>
              <select
                value={department}
                onChange={(e) => setDepartment(e.target.value as 'HR' | 'IT')}
                className="h-10 px-3 rounded-xl border border-[#e1e1eb] bg-white text-[13px] font-medium"
              >
                <option value="HR">HR Policy</option>
                <option value="IT">IT Policy</option>
              </select>
            </div>

            <div>
              <div className="text-[10.5px] font-semibold text-[#6d6d7c] mb-1">Access permission</div>
              <select
                value={audience}
                onChange={(e) => setAudience(e.target.value as 'employee' | 'admin')}
                className="h-10 px-3 rounded-xl border border-[#e1e1eb] bg-white text-[13px] font-medium"
              >
                <option value="employee">All employees</option>
                <option value="admin">Admins only</option>
              </select>
            </div>

            <button
              type="button"
              disabled={!file || uploading}
              onClick={() => void handleIngest()}
              className="h-10 mt-4 px-5 rounded-xl bg-[#c80f72] hover:bg-[#b00d64] disabled:opacity-40 text-white text-[13px] font-semibold"
            >
              {uploading ? 'Ingesting...' : 'Ingest'}
            </button>
          </div>
        </div>

        {/* Filter + Table */}
        <div className="bg-white rounded-3xl border border-[#ececf3] overflow-hidden shadow-[0_2px_10px_rgba(12,12,16,0.03)]">
          <div className="p-4 border-b border-[#ececf3] flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-1.5">
              {[
                { id: 'All', label: `All (${counts.all})` },
                { id: 'HR', label: `HR Docs (${counts.hr})` },
                { id: 'IT', label: `IT Docs (${counts.it})` },
              ].map((pill) => (
                <button
                  key={pill.id}
                  type="button"
                  onClick={() => setCategoryFilter(pill.id as typeof categoryFilter)}
                  className={`px-3.5 py-1.5 rounded-full text-[12px] font-semibold ${
                    categoryFilter === pill.id
                      ? 'bg-[#0b0b10] text-white'
                      : 'border border-[#e5e5ef] text-[#5d5d6b] hover:bg-[#f6f6fa]'
                  }`}
                >
                  {pill.label}
                </button>
              ))}
            </div>
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-[#8c8c9e] absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search policy title..."
                className="h-9 pl-8 pr-3 rounded-xl border border-[#e1e1eb] text-[12.5px] outline-none focus:border-[#c80f72]/60"
              />
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead className="bg-[#fafafe] text-[10.5px] uppercase tracking-[0.08em] text-[#7c7c8d]">
                <tr>
                  <th className="px-5 py-3 font-semibold">Document</th>
                  <th className="px-5 py-3 font-semibold">Dept</th>
                  <th className="px-5 py-3 font-semibold">Version</th>
                  <th className="px-5 py-3 font-semibold">Chunks</th>
                  <th className="px-5 py-3 font-semibold">Access</th>
                  <th className="px-5 py-3 font-semibold">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#f1f1f7]">
                {filtered.map((d) => (
                  <tr
                    key={d.doc_id}
                    onClick={() => setSelectedId(d.doc_id)}
                    className={`cursor-pointer transition-colors ${
                      selectedDoc?.doc_id === d.doc_id ? 'bg-[#fdf2f8]/60' : 'hover:bg-[#fafafe]'
                    }`}
                  >
                    <td className="px-5 py-3.5 font-bold text-[#0b0b10]">{d.filename}</td>
                    <td className="px-5 py-3.5">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${
                          d.category.toUpperCase() === 'HR'
                            ? 'bg-[#fce7f3] text-[#9d174d]'
                            : 'bg-[#ede9fe] text-[#6d28d9]'
                        }`}
                      >
                        {d.category}
                      </span>
                    </td>
                    <td className="px-5 py-3.5 font-mono text-[#6d6d7c]">v{d.version}</td>
                    <td className="px-5 py-3.5 text-[#0b0b10]">{d.chunk_count}</td>
                    <td className="px-5 py-3.5 text-[#5d5d6b]">
                      {d.audience === 'hr_admin'
                        ? 'HR Admin'
                        : d.audience === 'it_admin'
                          ? 'IT Admin'
                          : d.audience === 'employee'
                            ? 'All staff'
                            : d.audience}
                    </td>
                    <td className="px-5 py-3.5">
                      <span
                        className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold capitalize ${
                          d.status === 'published'
                            ? 'bg-[#d1fae5] text-[#065f46]'
                            : 'bg-[#fef3c7] text-[#92400e]'
                        }`}
                      >
                        {d.status === 'published' ? 'Indexed' : d.status}
                      </span>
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
