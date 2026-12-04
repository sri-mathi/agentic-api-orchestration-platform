"use client";
import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

interface ToolItem {
  tool_id: string;
  name: string;
  description: string;
  service: string;
  category: string;
  http_method: string;
  endpoint: string;
  risk_level: string;
  execution_status: string;
  execution_mode: string;
  executable: boolean;
  enabled: boolean;
  required_permissions: string[];
  input_schema: Record<string, unknown>;
}

export function ToolRegistryTab() {
  const [tools, setTools] = useState<ToolItem[]>([]);
  const [total, setTotal] = useState(0);
  const [search, setSearch] = useState("");
  const [executableOnly, setExecutableOnly] = useState<string>("all");
  const [selected, setSelected] = useState<ToolItem | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({ page_size: "30" });
      if (search.trim()) params.set("search", search.trim());
      if (executableOnly === "true") params.set("executable", "true");
      if (executableOnly === "false") params.set("executable", "false");
      const res = await apiFetch<{ items: ToolItem[]; total: number }>(`/api/tools?${params}`);
      setTools(res.items);
      setTotal(res.total);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load tools");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [executableOnly]);

  const toggleEnabled = async (t: ToolItem) => {
    await apiFetch(`/api/tools/${t.tool_id}/status`, {
      method: "PATCH",
      body: JSON.stringify({ enabled: !t.enabled }),
    });
    load();
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl font-semibold text-white">Tool Registry ({total} total)</h2>
        <div className="flex gap-2">
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search tool_id, endpoint..."
            className="rounded border border-slate-700 bg-slate-900 px-3 py-1.5 text-sm text-white"
          />
          <select
            value={executableOnly}
            onChange={(e) => setExecutableOnly(e.target.value)}
            className="rounded border border-slate-700 bg-slate-900 px-3 py-1.5 text-sm text-white"
          >
            <option value="all">All Tools</option>
            <option value="true">Executable Only</option>
            <option value="false">Registered Metadata Only</option>
          </select>
          <button onClick={load} className="rounded bg-sky-600 px-4 py-1.5 text-sm text-white">
            Search
          </button>
        </div>
      </div>

      {error && <div className="text-sm text-rose-400">{error}</div>}
      {loading ? (
        <div className="text-sm text-slate-400">Loading tools...</div>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-slate-800">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-900 text-slate-400">
              <tr>
                <th className="p-3">Tool ID</th>
                <th className="p-3">Method / Endpoint</th>
                <th className="p-3">Service</th>
                <th className="p-3">Lifecycle</th>
                <th className="p-3">Risk</th>
                <th className="p-3">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800 bg-slate-950/60">
              {tools.map((t) => (
                <tr key={t.tool_id} className="hover:bg-slate-900/50">
                  <td className="p-3 font-mono text-sky-300">{t.tool_id}</td>
                  <td className="p-3 text-slate-300">
                    <span className="mr-1.5 rounded bg-slate-800 px-1.5 py-0.5 font-mono">{t.http_method}</span>
                    {t.endpoint}
                  </td>
                  <td className="p-3 text-slate-400">{t.service}</td>
                  <td className="p-3">
                    <span className={`rounded px-2 py-0.5 ${t.executable ? "bg-emerald-950 text-emerald-300" : "bg-slate-800 text-slate-400"}`}>
                      {t.execution_status}
                    </span>
                  </td>
                  <td className="p-3 text-slate-300">{t.risk_level}</td>
                  <td className="p-3 space-x-2">
                    <button onClick={() => setSelected(t)} className="text-sky-400 hover:underline">
                      Schema
                    </button>
                    <button onClick={() => toggleEnabled(t)} className="text-amber-400 hover:underline">
                      {t.enabled ? "Disable" : "Enable"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selected && (
        <div className="rounded-lg border border-slate-700 bg-slate-900 p-4">
          <div className="mb-2 flex justify-between">
            <span className="font-mono text-sm font-semibold text-white">{selected.tool_id}</span>
            <button onClick={() => setSelected(null)} className="text-xs text-slate-400 hover:text-white">
              Close
            </button>
          </div>
          <p className="mb-2 text-xs text-slate-300">{selected.description}</p>
          <pre className="max-h-60 overflow-auto rounded bg-slate-950 p-3 text-xs text-slate-300">
            {JSON.stringify(
              {
                required_permissions: selected.required_permissions,
                execution_mode: selected.execution_mode,
                input_schema: selected.input_schema,
              },
              null,
              2
            )}
          </pre>
        </div>
      )}
    </div>
  );
}

