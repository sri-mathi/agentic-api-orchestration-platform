"use client";
import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

interface OverviewData {
  health: {
    postgresql: { healthy: boolean; status: string };
    bifrost: { healthy: boolean; status: string };
  };
  tool_stats: {
    total_registered: number;
    total_executable: number;
    total_non_executable: number;
    total_enabled: number;
  };
  execution_summary: {
    total: number;
    success: number;
    failed_or_blocked: number;
    success_rate: number;
    avg_duration_ms: number;
  };
  recent_failures: Array<{
    id: string;
    tool_id: string;
    status: string;
    error_message: string | null;
    created_at: string;
  }>;
  data_counts: Record<string, number>;
}

export function OverviewTab() {
  const [data, setData] = useState<OverviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch<OverviewData>("/api/evaluation/overview");
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load overview");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  if (loading) return <div className="text-slate-400">Loading platform overview...</div>;
  if (error) return <div className="rounded border border-rose-500/40 bg-rose-950/30 p-4 text-rose-300">Error: {error}</div>;
  if (!data) return null;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h2 className="text-xl font-semibold text-white">Platform Overview</h2>
        <button onClick={load} className="rounded bg-slate-800 px-3 py-1.5 text-sm text-slate-200 hover:bg-slate-700">
          Refresh
        </button>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-4">
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs uppercase text-slate-400">PostgreSQL</div>
          <div className={`mt-1 text-lg font-semibold ${data.health.postgresql.healthy ? "text-emerald-400" : "text-rose-400"}`}>
            {data.health.postgresql.healthy ? "Connected" : "Degraded"}
          </div>
          <div className="text-xs text-slate-500">{data.health.postgresql.status}</div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs uppercase text-slate-400">Bifrost Gateway</div>
          <div className={`mt-1 text-lg font-semibold ${data.health.bifrost.healthy ? "text-emerald-400" : "text-amber-400"}`}>
            {data.health.bifrost.healthy ? "Connected" : "Offline (Fallback Active)"}
          </div>
          <div className="text-xs text-slate-500">{data.health.bifrost.status}</div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs uppercase text-slate-400">Tool Registry</div>
          <div className="mt-1 text-lg font-semibold text-sky-400">
            {data.tool_stats.total_registered} Registered
          </div>
          <div className="text-xs text-slate-400">
            {data.tool_stats.total_executable} executable / {data.tool_stats.total_non_executable} metadata-only
          </div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs uppercase text-slate-400">Execution Success</div>
          <div className="mt-1 text-lg font-semibold text-emerald-400">
            {data.execution_summary.success_rate}%
          </div>
          <div className="text-xs text-slate-400">
            {data.execution_summary.total} runs | avg {data.execution_summary.avg_duration_ms} ms
          </div>
        </div>
      </div>

      <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
        <h3 className="mb-3 text-sm font-semibold text-slate-200">Normalized Financial Dataset (PostgreSQL)</h3>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-6">
          {Object.entries(data.data_counts).map(([k, v]) => (
            <div key={k} className="rounded border border-slate-800 bg-slate-950/60 p-3">
              <div className="text-xs capitalize text-slate-400">{k}</div>
              <div className="text-lg font-bold text-white">{v.toLocaleString()}</div>
            </div>
          ))}
        </div>
      </div>

      <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
        <h3 className="mb-3 text-sm font-semibold text-slate-200">Recent Failures / Guardrail Blocks</h3>
        {data.recent_failures.length === 0 ? (
          <div className="text-sm text-slate-400">No recent failures recorded.</div>
        ) : (
          <div className="space-y-2">
            {data.recent_failures.map((f) => (
              <div key={f.id} className="flex items-center justify-between rounded border border-slate-800 bg-slate-950/60 px-3 py-2 text-sm">
                <div>
                  <span className="font-mono text-sky-300">{f.tool_id}</span>
                  <span className="ml-3 text-slate-400">{f.error_message || "Blocked"}</span>
                </div>
                <span className="rounded bg-rose-950 px-2 py-0.5 text-xs text-rose-300">{f.status}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

