"use client";

import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { ManagedQuota, UsageRow } from "@/lib/types";
import { ErrorPanel } from "@/components/ErrorPanel";

export default function UsagePage() {
  const [quota, setQuota] = useState<ManagedQuota | null>(null);
  const [usage, setUsage] = useState<UsageRow[]>([]);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [q, u] = await Promise.all([
        apiRequest<ManagedQuota>("/ai/managed/quota"),
        apiRequest<UsageRow[]>("/ai/usage"),
      ]);
      setQuota(q);
      setUsage(u);
    } catch (e) {
      setError(e);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const used = Number(quota?.credits_used_usd || 0);
  const limit = Number(quota?.credit_limit_usd || 0);
  const pct = limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : 0;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Managed AI Usage</h1>
        <p className="mt-1 text-sm text-slate-600">Credits, monthly quotas, and per-task cost attribution.</p>
      </div>

      <ErrorPanel error={error} onRetry={() => void load()} />

      <section className="rounded-xl border border-slate-200 bg-white p-6">
        <h2 className="text-lg font-semibold">Available credits</h2>
        {quota ? (
          <>
            <p className="mt-2 text-3xl font-bold text-indigo-700">${quota.credits_remaining_usd}</p>
            <p className="mt-1 text-sm text-slate-600">
              Used ${used} of ${limit} · {quota.tokens_used ?? 0} of {quota.token_limit ?? 0} tokens
              {quota.period_end ? ` · period ends ${quota.period_end}` : ""}
            </p>
            <div
              role="progressbar"
              aria-valuenow={pct}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-label="Credit usage"
              className="mt-3 h-2.5 w-full overflow-hidden rounded-full bg-slate-200"
            >
              <div className="h-full bg-indigo-600" style={{ width: `${pct}%` }} />
            </div>
          </>
        ) : (
          <p className="mt-2 text-sm text-slate-500">No active Managed AI quota.</p>
        )}
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-6">
        <h2 className="text-lg font-semibold">Usage history</h2>
        {usage.length === 0 ? (
          <p className="mt-3 text-sm text-slate-500">No AI usage recorded yet.</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="py-2 pr-4">Provider / Model</th>
                  <th className="py-2 pr-4">Mode</th>
                  <th className="py-2 pr-4">Task</th>
                  <th className="py-2 pr-4">Requests</th>
                  <th className="py-2 pr-4">Tokens</th>
                  <th className="py-2">Est. cost (USD)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {usage.map((row, i) => (
                  <tr key={`${row.provider_type}-${row.model_id}-${row.ai_mode}-${row.task_type || i}`}>
                    <td className="py-2 pr-4 font-medium">{row.provider_type} / {row.model_id}</td>
                    <td className="py-2 pr-4">{row.ai_mode}</td>
                    <td className="py-2 pr-4">{row.task_type || "general_assistant"}</td>
                    <td className="py-2 pr-4">{row.requests}</td>
                    <td className="py-2 pr-4">{row.total_tokens}</td>
                    <td className="py-2">${row.estimated_cost_usd}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
