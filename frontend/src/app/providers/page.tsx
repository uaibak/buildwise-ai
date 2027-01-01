"use client";

import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { ProviderConnection, ProviderType } from "@/lib/types";
import { ErrorPanel } from "@/components/ErrorPanel";

const PROVIDERS: Array<{ value: ProviderType; label: string }> = [
  { value: "openai", label: "OpenAI" },
  { value: "anthropic", label: "Anthropic" },
  { value: "gemini", label: "Google Gemini" },
  { value: "ollama", label: "Ollama (local)" },
  { value: "lm_studio", label: "LM Studio (local)" },
  { value: "custom_openai", label: "Custom OpenAI-compatible" },
];

export default function ProvidersPage() {
  const [connections, setConnections] = useState<ProviderConnection[]>([]);
  const [providerType, setProviderType] = useState<ProviderType>("openai");
  const [displayName, setDisplayName] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [endpointUrl, setEndpointUrl] = useState("");
  const [allowLocal, setAllowLocal] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      setConnections(await apiRequest<ProviderConnection[]>("/ai/providers"));
    } catch (e) {
      setError(e);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await apiRequest("/ai/providers", {
        method: "POST",
        body: {
          provider_type: providerType,
          display_name: displayName || providerType,
          api_key: apiKey,
          ...(endpointUrl ? { endpoint_url: endpointUrl, allow_local_endpoint: allowLocal } : {}),
        },
      });
      setDisplayName("");
      setApiKey("");
      setEndpointUrl("");
      setNotice("Connection saved with an encrypted credential.");
      await load();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function test(id: string) {
    setError(null);
    setNotice(null);
    try {
      const result = await apiRequest<{ status: string; message?: string }>(
        `/ai/providers/${id}/test`,
        { method: "POST" },
      );
      setNotice(`Connection test: ${result.status}${result.message ? ` — ${result.message}` : ""}`);
      await load();
    } catch (e) {
      setError(e);
      await load();
    }
  }

  async function rotate(id: string) {
    const nextKey = window.prompt("Enter the replacement API key (never stored in the browser):");
    if (!nextKey) return;
    setError(null);
    try {
      await apiRequest(`/ai/providers/${id}/rotate-key`, {
        method: "POST",
        body: { api_key: nextKey },
      });
      setNotice("Credential rotated securely.");
      await load();
    } catch (e) {
      setError(e);
    }
  }

  async function remove(id: string) {
    if (!window.confirm("Revoke and delete this provider connection?")) return;
    setError(null);
    try {
      await apiRequest(`/ai/providers/${id}`, { method: "DELETE" });
      setNotice("Connection revoked and deleted.");
      await load();
    } catch (e) {
      setError(e);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Provider Configuration</h1>
        <p className="mt-1 text-sm text-slate-600">
          Add your own API keys for BYOAI. Credentials are encrypted at rest; only a masked hint is shown here.
        </p>
      </div>

      <ErrorPanel error={error} />
      {notice && <p role="status" className="rounded-md bg-emerald-50 p-3 text-sm text-emerald-800">{notice}</p>}

      <form onSubmit={create} className="space-y-4 rounded-xl border border-slate-200 bg-white p-6">
        <h2 className="text-lg font-semibold">Add a BYOAI connection</h2>
        <div className="grid gap-4 md:grid-cols-2">
          <div>
            <label htmlFor="providerType" className="block text-sm font-medium">Provider</label>
            <select
              id="providerType"
              value={providerType}
              onChange={(e) => setProviderType(e.target.value as ProviderType)}
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
            >
              {PROVIDERS.map((p) => (
                <option key={p.value} value={p.value}>{p.label}</option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="displayName" className="block text-sm font-medium">Display name</label>
            <input
              id="displayName"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              placeholder="e.g. Personal OpenAI"
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
        </div>
        <div>
          <label htmlFor="apiKey" className="block text-sm font-medium">API key</label>
          <input
            id="apiKey"
            type="password"
            required
            autoComplete="off"
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
          />
        </div>
        <div>
          <label htmlFor="endpointUrl" className="block text-sm font-medium">Custom endpoint URL (optional)</label>
          <input
            id="endpointUrl"
            type="url"
            value={endpointUrl}
            onChange={(e) => setEndpointUrl(e.target.value)}
            placeholder="https://gateway.example.com/v1"
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
          />
          <label className="mt-2 flex items-center gap-2 text-xs text-slate-600">
            <input
              type="checkbox"
              checked={allowLocal}
              onChange={(e) => setAllowLocal(e.target.checked)}
            />
            Explicitly allow approved local endpoint (Ollama / LM Studio, server config required)
          </label>
        </div>
        <button
          type="submit"
          disabled={busy}
          className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {busy ? "Saving…" : "Save connection"}
        </button>
      </form>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Saved connections</h2>
        {connections.length === 0 && (
          <p className="rounded-lg border border-dashed border-slate-300 bg-white p-6 text-sm text-slate-500">
            No BYOAI connections yet.
          </p>
        )}
        {connections.map((c) => (
          <div key={c.id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white p-4">
            <div>
              <p className="font-semibold">{c.display_name} <span className="text-xs font-normal text-slate-500">({c.provider_type})</span></p>
              <p className="mt-1 font-mono text-xs text-slate-600">{c.masked_credential_hint}</p>
              <p className="mt-1 text-xs text-slate-500">
                Status: <strong>{c.status}</strong>
                {c.last_error_code ? ` · last error: ${c.last_error_code}` : ""}
                {c.endpoint_url ? ` · ${c.endpoint_url}` : ""}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <button type="button" onClick={() => void test(c.id)} className="rounded border border-slate-300 px-2.5 py-1 text-xs font-medium hover:bg-slate-50">Test</button>
              <button type="button" onClick={() => void rotate(c.id)} className="rounded border border-slate-300 px-2.5 py-1 text-xs font-medium hover:bg-slate-50">Rotate key</button>
              <button type="button" onClick={() => void remove(c.id)} className="rounded border border-red-300 px-2.5 py-1 text-xs font-medium text-red-700 hover:bg-red-50">Delete</button>
            </div>
          </div>
        ))}
      </section>
    </div>
  );
}
