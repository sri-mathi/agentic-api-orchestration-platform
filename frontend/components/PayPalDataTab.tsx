"use client";
import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

type EntityType = "customers" | "invoices" | "transactions" | "disputes" | "refunds";

export function PayPalDataTab() {
  const [entity, setEntity] = useState<EntityType>("customers");
  const [items, setItems] = useState<Array<Record<string, unknown>>>([]);
  const [total, setTotal] = useState(0);
  const [sales, setSales] = useState<Array<{ currency: string; total_sales: string; transaction_count: number }>>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = async (target: EntityType) => {
    setLoading(true);
    setError(null);
    try {
      const [listRes, salesRes] = await Promise.all([
        apiFetch<{ items: Array<Record<string, unknown>>; total: number }>(`/api/paypal-data/${target}?page_size=15`),
        apiFetch<{ totals_by_currency: Array<{ currency: string; total_sales: string; transaction_count: number }> }>("/api/analytics/sales-summary?days=30"),
      ]);
      setItems(listRes.items);
      setTotal(listRes.total);
      setSales(salesRes.totals_by_currency);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load PayPal data");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load(entity);
  }, [entity]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-xl font-semibold text-white">PayPal Data Explorer ({total.toLocaleString()} {entity})</h2>
        <div className="flex gap-1.5">
          {(["customers", "invoices", "transactions", "disputes", "refunds"] as EntityType[]).map((e) => (
            <button
              key={e}
              onClick={() => setEntity(e)}
              className={`rounded px-3 py-1 text-xs capitalize ${entity === e ? "bg-sky-600 text-white" : "bg-slate-800 text-slate-300"}`}
            >
              {e}
            </button>
          ))}
        </div>
      </div>

      {sales.length > 0 && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          {sales.map((s) => (
            <div key={s.currency} className="rounded border border-slate-800 bg-slate-900/70 p-3">
              <div className="text-xs text-slate-400">30d Completed Sales ({s.currency})</div>
              <div className="text-lg font-bold text-emerald-400">
                {s.currency} {Number(s.total_sales).toLocaleString()}
              </div>
              <div className="text-xs text-slate-500">{s.transaction_count.toLocaleString()} transactions</div>
            </div>
          ))}
        </div>
      )}

      {error && <div className="text-sm text-rose-400">{error}</div>}
      {loading ? (
        <div className="text-sm text-slate-400">Loading {entity}...</div>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-slate-800">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-900 text-slate-400">
              <tr>
                {items[0] &&
                  Object.keys(items[0])
                    .filter((k) => k !== "id")
                    .map((k) => (
                      <th key={k} className="p-2.5 capitalize">
                        {k.replace(/_/g, " ")}
                      </th>
                    ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800 bg-slate-950/60">
              {items.map((row, idx) => (
                <tr key={idx}>
                  {Object.entries(row)
                    .filter(([k]) => k !== "id")
                    .map(([k, v]) => (
                      <td key={k} className="p-2.5 text-slate-300">
                        {k === "data_source" ? (
                          <span className="rounded bg-indigo-950 px-2 py-0.5 font-mono text-indigo-300">
                            {String(v)}
                          </span>
                        ) : (
                          String(v ?? "-")
                        )}
                      </td>
                    ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

