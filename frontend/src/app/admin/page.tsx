"use client";

import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { AdminHealth, ManagedQuota, UsageRow } from "@/lib/types";
import { ErrorPanel } from "@/components/ErrorPanel";

interface UsageSummary {
  total_requests: number;
  total_tokens: number;
  total_estimated_cost_usd: string;
  by_task: Array<{ task_type: string; requests: number; estimated_cost_usd: string }>;
}

export default function AdminPage() {
  const [health, setHealth] = useState<AdminHealth | null>(null);
  const [usage, setUsage] = useState<UsageRow[]>([]);
  const [summary, setSummary] = useState<UsageSummary | null>(null);
  const [quotas, setQuotas] = useState<ManagedQuota[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [h, u, s, q] = await Promise.all([
        apiRequest<AdminHealth>("/admin/ai/health"),
        apiRequest<UsageRow[]>("/admin/ai/usage"),
        apiRequest<UsageSummary>("/admin/ai/usage/summary"),
        apiRequest<ManagedQuota[]>("/admin/ai/quotas"),
      ]);
      setHealth(h);
      setUsage(u);
      setSummary(s);
      setQuotas(q);
    } catch (e) {
      setError(e);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function adminAction(path: string, method: "POST" = "POST") {
    setError(null);
    setNotice(null);
    try {
      await apiRequest(path, { method });
      setNotice(`Action completed: ${path}`);
      await load();
    } catch (e) {
      setError(e);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Administration Dashboard</h1>
          <p className="mt-1 text-sm text-slate-600">
            Provider/model health, managed availability, quotas, and estimated cost attribution.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium hover:bg-slate-50"
        >
          Refresh
        </button>
      </div>

      <ErrorPanel error={error} onRetry={() => void load()} />
      {notice && <p role="status" className="rounded-md bg-emerald-50 p-3 text-sm text-emerald-800">{notice}</p>}

      <section className="grid gap-4 sm:grid-cols-3">
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <p className="text-xs uppercase text-slate-500">Total requests</p>
          <p className="mt-1 text-2xl font-bold">{summary?.total_requests ?? 0}</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <p className="text-xs uppercase text-slate-500">Total tokens</p>
          <p className="mt-1 text-2xl font-bold">{summary?.total_tokens ?? 0}</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <p className="text-xs uppercase text-slate-500">Est. cost (USD)</p>
          <p className="mt-1 text-2xl font-bold">${summary?.total_estimated_cost_usd ?? "0"}</p>
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-6">
        <h2 className="text-lg font-semibold">Model health & circuit breakers</h2>
        <p className="mt-1 text-xs text-slate-500">
          Cache backend: {health?.cache_backend || "—"} · rate limit: {health?.rate_limit_requests_per_minute || "—"} req/min ·
          failure threshold: {health?.health_failure_threshold || "—"}
        </p>
        <div className="mt-4 space-y-2">
          {health?.models.map((m) => (
            <div key={m.model_id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 p-3 text-sm">
              <div>
                <p className="font-semibold">{m.model_id}</p>
                <p className="text-xs text-slate-500">
                  status: <strong>{m.health_status}</strong> · circuit: <strong>{m.circuit_state}</strong> ·
                  failures: {m.consecutive_failures}{m.last_error_code ? ` · ${m.last_error_code}` : ""}
                </p>
              </div>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => void adminAction(`/admin/ai/models/${encodeURIComponent(m.model_id)}/health-check`)}
                  className="rounded border border-slate-300 px-2.5 py-1 text-xs font-medium hover:bg-slate-50"
                >
                  Health check
                </button>
                <button
                  type="button"
                  onClick={() => void adminAction(`/admin/ai/models/${encodeURIComponent(m.model_id)}/disable`)}
                  className="rounded border border-red-300 px-2.5 py-1 text-xs font-medium text-red-700 hover:bg-red-50"
                >
                  Disable
                </button>
                <button
                  type="button"
                  onClick={() => void adminAction(`/admin/ai/models/${encodeURIComponent(m.model_id)}/enable`)}
                  className="rounded border border-emerald-300 px-2.5 py-1 text-xs font-medium text-emerald-800 hover:bg-emerald-50"
                >
                  Enable
                </button>
              </div>
            </div>
          ))}
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-6">
        <h2 className="text-lg font-semibold">Recent health events</h2>
        {!health?.recent_events.length ? (
          <p className="mt-2 text-sm text-slate-500">No health transitions recorded.</p>
        ) : (
          <ul className="mt-3 space-y-1 text-sm">
            {health.recent_events.map((e, i) => (
              <li key={i} className="border-b border-slate-100 py-1.5 text-slate-700">
                <span className="font-mono text-xs">{e.occurred_at}</span> · {e.model_id || e.provider_type}:{" "}
                {e.previous_status} → <strong>{e.new_status}</strong> ({e.previous_circuit_state} → {e.new_circuit_state})
                {e.reason ? ` — ${e.reason}` : ""}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="grid gap-6 md:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-6">
          <h2 className="text-lg font-semibold">Usage by provider / model</h2>
          {usage.length === 0 ? (
            <p className="mt-2 text-sm text-slate-500">No usage yet.</p>
          ) : (
            <ul className="mt-3 space-y-2 text-sm">
              {usage.map((row, i) => (
                <li key={i} className="flex justify-between border-b border-slate-100 py-1.5">
                  <span>{row.provider_type} / {row.model_id} ({row.ai_mode})</span>
                  <span className="font-semibold">${row.estimated_cost_usd}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-6">
          <h2 className="text-lg font-semibold">Managed quotas</h2>
          {quotas.length === 0 ? (
            <p className="mt-2 text-sm text-slate-500">No quotas configured.</p>
          ) : (
            <ul className="mt-3 space-y-2 text-sm">
              {quotas.map((q) => (
                <li key={q.quota_id} className="border-b border-slate-100 py-1.5">
                  <p className="font-medium">{q.plan_name || "Plan"} — ${q.credits_remaining_usd} remaining</p>
                  <p className="text-xs text-slate-500">{q.tokens_used ?? 0} / {q.token_limit ?? 0} tokens</p>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
    </div>
  );
}
