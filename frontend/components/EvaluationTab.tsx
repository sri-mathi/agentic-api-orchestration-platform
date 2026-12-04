"use client";
import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

interface BenchmarkReport {
  run_id: string;
  timestamp: string;
  total_queries: number;
  registry_size: number;
  retrieval_metrics: {
    recall_at_k: number;
    intent_routed_recall_at_k?: number;
    precision_at_k: number;
    mrr: number;
    ndcg_at_k: number;
    avg_discovery_latency_ms: number;
    recall_by_category: Record<string, number>;
  };
  baseline_comparison: {
    full_registry_tools_per_prompt: number;
    dynamic_top_k_tools_per_prompt: number;
    context_token_reduction_pct: number;
  };
  rag_metrics: {
    cases_evaluated: number;
    answer_grounding: number;
    context_recall: number;
    citation_correctness: number;
  };
}

export function EvaluationTab() {
  const [runs, setRuns] = useState<BenchmarkReport[]>([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadHistory = async () => {
    try {
      const res = await apiFetch<{ runs: BenchmarkReport[] }>("/api/evaluation/history");
      setRuns(res.runs);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load benchmark history");
    }
  };

  useEffect(() => {
    loadHistory();
  }, []);

  const runNow = async () => {
    setRunning(true);
    setError(null);
    try {
      await apiFetch<BenchmarkReport>("/api/evaluation/run?top_k=7", { method: "POST" });
      await loadHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Benchmark run failed");
    } finally {
      setRunning(false);
    }
  };

  const latest = runs[0];

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <h2 className="text-xl font-semibold text-white">Evaluation & Benchmark (60 Queries + RAGAS)</h2>
        <button
          onClick={runNow}
          disabled={running}
          className="rounded bg-sky-600 px-4 py-2 text-sm font-medium text-white hover:bg-sky-500 disabled:opacity-50"
        >
          {running ? "Running 60-Query Benchmark..." : "Run Benchmark"}
        </button>
      </div>

      {error && <div className="text-sm text-rose-400">{error}</div>}
      {!latest ? (
        <div className="text-sm text-slate-400">No benchmark runs recorded yet. Click Run Benchmark.</div>
      ) : (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
            <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs text-slate-400">Recall@7</div>
              <div className="text-2xl font-bold text-sky-400">{latest.retrieval_metrics.recall_at_k}</div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs text-slate-400">MRR</div>
              <div className="text-2xl font-bold text-indigo-400">{latest.retrieval_metrics.mrr}</div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs text-slate-400">NDCG@7</div>
              <div className="text-2xl font-bold text-emerald-400">{latest.retrieval_metrics.ndcg_at_k}</div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs text-slate-400">Token Reduction</div>
              <div className="text-2xl font-bold text-emerald-400">
                {latest.baseline_comparison.context_token_reduction_pct}%
              </div>
              <div className="text-xs text-slate-500">
                {latest.baseline_comparison.full_registry_tools_per_prompt} → {latest.baseline_comparison.dynamic_top_k_tools_per_prompt} tools
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs text-slate-400">RAG Citation Accuracy</div>
              <div className="text-2xl font-bold text-amber-400">
                {latest.rag_metrics.citation_correctness}
              </div>
            </div>
          </div>

          <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
            <h3 className="mb-2 text-xs font-semibold uppercase text-slate-400">Recall@7 by Category</h3>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {Object.entries(latest.retrieval_metrics.recall_by_category).map(([cat, score]) => (
                <div key={cat} className="flex justify-between rounded bg-slate-950 px-3 py-2 text-xs">
                  <span className="capitalize text-slate-300">{cat}</span>
                  <span className="font-mono text-sky-300">{score}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

