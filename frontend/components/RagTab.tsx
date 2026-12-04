"use client";
import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

interface DocMeta {
  doc_id: string;
  title: string;
  source_file: string;
  access_scope: string;
  chunk_count: number;
}

interface RagResp {
  answer: string;
  model_used: string;
  latency_ms: number;
  citations: Array<{
    source_file: string;
    section_title: string;
    score: number;
    snippet: string;
  }>;
}

export function RagTab() {
  const [docs, setDocs] = useState<DocMeta[]>([]);
  const [question, setQuestion] = useState("Explain the PayPal invoice lifecycle");
  const [ragRes, setRagRes] = useState<RagResp | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<{ documents: DocMeta[] }>("/api/documents")
      .then((d) => setDocs(d.documents))
      .catch(() => {});
  }, []);

  const ask = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch<RagResp>("/api/documents/query", {
        method: "POST",
        body: JSON.stringify({ query: question, top_k: 4 }),
      });
      setRagRes(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "RAG query failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-4">
      <h2 className="text-xl font-semibold text-white">Independent RAG Pipeline</h2>

      <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
        <div className="mb-2 text-xs font-semibold uppercase text-slate-400">
          Indexed Knowledge Base ({docs.length} documents)
        </div>
        <div className="flex flex-wrap gap-2">
          {docs.map((d) => (
            <span key={d.doc_id} className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-300">
              {d.source_file} ({d.chunk_count} chunks, {d.access_scope})
            </span>
          ))}
        </div>
      </div>

      <div className="flex gap-2">
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          className="flex-1 rounded border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
        />
        <button onClick={ask} disabled={loading} className="rounded bg-sky-600 px-5 py-2 text-sm text-white">
          {loading ? "Retrieving..." : "Ask Docs"}
        </button>
      </div>

      {error && <div className="text-sm text-rose-400">{error}</div>}
      {ragRes && (
        <div className="space-y-3">
          <div className="rounded-lg border border-slate-800 bg-slate-900/80 p-4">
            <div className="mb-2 text-xs text-slate-400">
              Model: {ragRes.model_used} | Latency: {ragRes.latency_ms} ms
            </div>
            <p className="whitespace-pre-wrap text-sm text-slate-100">{ragRes.answer}</p>
          </div>
          <div className="space-y-2">
            <div className="text-xs font-semibold uppercase text-slate-400">Cited Sources</div>
            {ragRes.citations.map((c, idx) => (
              <div key={idx} className="rounded border border-slate-800 bg-slate-950/70 p-3 text-xs">
                <div className="font-semibold text-sky-300">
                  {c.source_file} — {c.section_title} (score: {c.score})
                </div>
                <div className="mt-1 text-slate-400">{c.snippet}</div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

