"use client";
import { useState } from "react";
import { apiFetch } from "@/lib/api";

interface Candidate {
  tool_id: string;
  name: string;
  bm25_score?: number;
  vector_score?: number;
  hybrid_score?: number;
  rerank_score?: number;
  executable?: boolean;
}

interface DiscoveryResp {
  total_indexed: number;
  filtered_pool_size: number;
  latency_ms: number;
  confidence_passed: boolean;
  needs_clarification: boolean;
  bm25_candidates: Candidate[];
  vector_candidates: Candidate[];
  merged_candidates: Candidate[];
  reranked_candidates: Candidate[];
  selected_tools: Candidate[];
}

export function DiscoveryTab() {
  const [query, setQuery] = useState("Show open disputes for user_123");
  const [data, setData] = useState<DiscoveryResp | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const runSearch = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch<DiscoveryResp>("/api/discovery/search", {
        method: "POST",
        body: JSON.stringify({ query, top_k: 7 }),
      });
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Discovery search failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-4">
      <h2 className="text-xl font-semibold text-white">Dynamic Discovery Visualizer</h2>
      <div className="flex gap-2">
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className="flex-1 rounded border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
        />
        <button
          onClick={runSearch}
          disabled={loading}
          className="rounded bg-sky-600 px-5 py-2 text-sm font-medium text-white hover:bg-sky-500"
        >
          {loading ? "Searching..." : "Visualize"}
        </button>
      </div>

      {error && <div className="text-sm text-rose-400">{error}</div>}
      {data && (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-3 text-xs text-slate-300">
            <span className="rounded bg-slate-800 px-2.5 py-1">Indexed: {data.total_indexed}</span>
            <span className="rounded bg-slate-800 px-2.5 py-1">Filtered Pool: {data.filtered_pool_size}</span>
            <span className="rounded bg-slate-800 px-2.5 py-1">Latency: {data.latency_ms} ms</span>
            <span className="rounded bg-emerald-950 px-2.5 py-1 text-emerald-300">
              Selected Top-K: {data.selected_tools.length}
            </span>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            {[
              { title: "1. BM25 Keyword", list: data.bm25_candidates, key: "bm25_score" as const },
              { title: "2. Vector Semantic", list: data.vector_candidates, key: "vector_score" as const },
              { title: "3. Cross-Encoder Reranked", list: data.reranked_candidates, key: "rerank_score" as const },
            ].map((col) => (
              <div key={col.title} className="rounded-lg border border-slate-800 bg-slate-900/70 p-3">
                <h3 className="mb-2 text-xs font-semibold uppercase text-slate-400">{col.title}</h3>
                <div className="space-y-1.5">
                  {col.list.map((c) => (
                    <div key={c.tool_id} className="flex items-center justify-between rounded bg-slate-950 px-2.5 py-1.5 text-xs">
                      <span className="truncate font-mono text-sky-300">{c.tool_id}</span>
                      <span className="ml-2 font-mono text-slate-300">{c[col.key] ?? 0}</span>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

