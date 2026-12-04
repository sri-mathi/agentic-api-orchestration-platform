"use client";
import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

interface ExecItem {
  id: string;
  trace_id?: string;
  tool_id: string;
  service_name: string;
  execution_mode: string;
  status: string;
  approval_status: string;
  duration_ms: number;
  error_message: string | null;
  created_at: string;
}

export function ExecutionMonitorTab() {
  const [items, setItems] = useState<ExecItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch<{ items: ExecItem[] }>("/api/tools/executions?limit=30");
      setItems(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load executions");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="text-xl font-semibold text-white">Execution Monitor (Redacted Audit)</h2>
        <button onClick={load} className="rounded bg-slate-800 px-3 py-1.5 text-sm text-slate-200">
          Refresh
        </button>
      </div>
      {error && <div className="text-sm text-rose-400">{error}</div>}
      {loading ? (
        <div className="text-sm text-slate-400">Loading executions...</div>
      ) : items.length === 0 ? (
        <div className="text-sm text-slate-400">No tool executions recorded yet.</div>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-slate-800">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-900 text-slate-400">
              <tr>
                <th className="p-3">Tool ID</th>
                <th className="p-3">Mode</th>
                <th className="p-3">Status</th>
                <th className="p-3">Approval</th>
                <th className="p-3">Duration</th>
                <th className="p-3">Error (Redacted)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800 bg-slate-950/60">
              {items.map((e) => (
                <tr key={e.id}>
                  <td className="p-3 font-mono text-sky-300">{e.tool_id}</td>
                  <td className="p-3 text-slate-400">{e.execution_mode}</td>
                  <td className="p-3">
                    <span className={`rounded px-2 py-0.5 ${e.status === "SUCCESS" ? "bg-emerald-950 text-emerald-300" : "bg-amber-950 text-amber-300"}`}>
                      {e.status}
                    </span>
                  </td>
                  <td className="p-3 text-slate-300">{e.approval_status}</td>
                  <td className="p-3 text-slate-300">{e.duration_ms} ms</td>
                  <td className="p-3 text-rose-300">{e.error_message || "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

