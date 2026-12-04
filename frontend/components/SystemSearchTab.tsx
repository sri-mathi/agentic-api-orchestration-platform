"use client";
import { useState } from "react";
import { apiFetch } from "@/lib/api";

export function SystemSearchTab() {
  const [toolQuery, setToolQuery] = useState("refund");
  const [tools, setTools] = useState<Array<Record<string, unknown>>>([]);
  const [failedExecs, setFailedExecs] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(false);

  const searchCapabilities = async () => {
    setLoading(true);
    try {
      const [tRes, fRes] = await Promise.all([
        apiFetch<{ items: Array<Record<string, unknown>> }>(
          `/api/system-search/tools?query=${encodeURIComponent(toolQuery)}`
        ),
        apiFetch<{ items: Array<Record<string, unknown>> }>("/api/system-search/executions/failed"),
      ]);
      setTools(tRes.items);
      setFailedExecs(fRes.items);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-4">
      <h2 className="text-xl font-semibold text-white">System Search (Capabilities & Logs)</h2>
      <div className="flex gap-2">
        <input
          value={toolQuery}
          onChange={(e) => setToolQuery(e.target.value)}
          placeholder="Search capabilities (e.g., refund, invoice, dispute)..."
          className="flex-1 rounded border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
        />
        <button onClick={searchCapabilities} disabled={loading} className="rounded bg-sky-600 px-5 py-2 text-sm text-white">
          {loading ? "Searching..." : "Search System"}
        </button>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="mb-2 text-xs font-semibold uppercase text-slate-400">
            Matching Capabilities ({tools.length})
          </h3>
          <div className="space-y-2">
            {tools.map((t, idx) => (
              <div key={idx} className="rounded bg-slate-950 p-2.5 text-xs">
                <div className="font-mono text-sky-300">{String(t.tool_id)}</div>
                <div className="text-slate-400">{String(t.http_method)} {String(t.endpoint)}</div>
                <div className="mt-1 text-slate-500">
                  Permissions: {JSON.stringify(t.required_permissions)} | Status: {String(t.execution_status)}
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="mb-2 text-xs font-semibold uppercase text-slate-400">
            Failed / Blocked Executions ({failedExecs.length})
          </h3>
          <div className="space-y-2">
            {failedExecs.map((f, idx) => (
              <div key={idx} className="rounded bg-slate-950 p-2.5 text-xs">
                <div className="flex justify-between">
                  <span className="font-mono text-rose-300">{String(f.tool_id)}</span>
                  <span className="text-amber-300">{String(f.status)}</span>
                </div>
                <div className="mt-1 text-slate-400">{String(f.error_message || "-")}</div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

