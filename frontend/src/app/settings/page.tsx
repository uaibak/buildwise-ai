"use client";

import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { AIModelInfo, AIMode, AIPreferences, ProviderConnection } from "@/lib/types";
import { ConfirmationCard } from "@/components/ConfirmationCard";
import { ErrorPanel } from "@/components/ErrorPanel";

export default function SettingsPage() {
  const [prefs, setPrefs] = useState<AIPreferences | null>(null);
  const [models, setModels] = useState<AIModelInfo[]>([]);
  const [connections, setConnections] = useState<ProviderConnection[]>([]);
  const [selectedModel, setSelectedModel] = useState("");
  const [selectedConnection, setSelectedConnection] = useState("");
  const [disclosure, setDisclosure] = useState(false);
  const [pendingMode, setPendingMode] = useState<AIMode | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [p, m, c] = await Promise.all([
        apiRequest<AIPreferences>("/ai/preferences"),
        apiRequest<AIModelInfo[]>("/ai/models"),
        apiRequest<ProviderConnection[]>("/ai/providers"),
      ]);
      setPrefs(p);
      setModels(m);
      setConnections(c);
      setSelectedModel(p.model_id || "");
      setSelectedConnection(p.provider_connection_id || "");
      setDisclosure(p.third_party_disclosure_ack);
    } catch (e) {
      setError(e);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const currentMode = prefs?.mode || "BYOAI";
  const activeConnection = connections.find((c) => c.id === prefs?.provider_connection_id);

  async function save(payload: Record<string, unknown>, successMessage: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await apiRequest("/ai/preferences", { method: "PATCH", body: payload });
      setNotice(successMessage);
      await load();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">AI Settings</h1>
        <p className="mt-1 text-sm text-slate-600">
          Explicit consent is required before switching billing modes. Failures never trigger an automatic switch.
        </p>
      </div>

      <ErrorPanel error={error} />
      {notice && <p role="status" className="rounded-md bg-emerald-50 p-3 text-sm text-emerald-800">{notice}</p>}

      <section className="rounded-xl border border-slate-200 bg-white p-6">
        <h2 className="text-lg font-semibold">Current configuration</h2>
        <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2">
          <div><dt className="text-slate-500">AI mode</dt><dd className="font-semibold">{currentMode}</dd></div>
          <div><dt className="text-slate-500">Model</dt><dd className="font-semibold">{prefs?.model_id || "Default (task-routed)"}</dd></div>
          <div>
            <dt className="text-slate-500">Connection status</dt>
            <dd className="font-semibold">
              {currentMode === "MANAGED"
                ? "BuildWise-managed"
                : activeConnection ? `${activeConnection.display_name} — ${activeConnection.status}` : "No active BYOAI connection"}
            </dd>
          </div>
          <div><dt className="text-slate-500">Allowed modes (org policy)</dt><dd className="font-semibold">{prefs?.allowed_modes.join(", ") || "BYOAI, MANAGED"}</dd></div>
        </dl>
      </section>

      {pendingMode && (
        <ConfirmationCard
          title={`Switch billing mode to ${pendingMode}?`}
          description={
            pendingMode === "BYOAI"
              ? "BYOAI transmits minimum project context to your chosen third-party provider. Your saved key will be used; errors will not fall back to Managed AI."
              : "Managed AI uses BuildWise credits and quotas. If credits run out, your saved BYOAI key will never be used automatically."
          }
          confirmationId="mode-switch"
          busy={busy}
          onCancel={() => setPendingMode(null)}
          onConfirm={() => {
            const mode = pendingMode;
            setPendingMode(null);
            void save(
              { scope: "USER", mode, explicit_mode_switch_consent: true, third_party_disclosure_ack: disclosure },
              `Switched to ${mode}.`,
            );
          }}
        />
      )}

      <section className="space-y-4 rounded-xl border border-slate-200 bg-white p-6">
        <h2 className="text-lg font-semibold">Update AI preferences</h2>
        <div className="grid gap-4 md:grid-cols-2">
          <div>
            <label htmlFor="modeSelect" className="block text-sm font-medium">AI mode</label>
            <select
              id="modeSelect"
              value={currentMode}
              onChange={(e) => {
                const target = e.target.value as AIMode;
                if (target !== currentMode) setPendingMode(target);
              }}
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="MANAGED">BuildWise-Managed AI</option>
              <option value="BYOAI">Bring Your Own AI</option>
            </select>
          </div>
          <div>
            <label htmlFor="modelSelect" className="block text-sm font-medium">Preferred model</label>
            <select
              id="modelSelect"
              value={selectedModel}
              onChange={(e) => setSelectedModel(e.target.value)}
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="">Default (task-routed)</option>
              {models.filter((m) => m.is_enabled).map((m) => (
                <option key={m.id} value={m.model_id}>{m.display_name} ({m.provider_type})</option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="connectionSelect" className="block text-sm font-medium">BYOAI connection</label>
            <select
              id="connectionSelect"
              value={selectedConnection}
              onChange={(e) => setSelectedConnection(e.target.value)}
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="">Automatic</option>
              {connections.map((c) => (
                <option key={c.id} value={c.id}>{c.display_name} ({c.status})</option>
              ))}
            </select>
          </div>
        </div>
        <label className="flex items-start gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={disclosure}
            onChange={(e) => setDisclosure(e.target.checked)}
            className="mt-0.5"
          />
          I understand that BYOAI sends minimum necessary project context to my selected third-party provider.
        </label>
        <button
          type="button"
          disabled={busy}
          onClick={() => void save(
            {
              scope: "USER",
              model_id: selectedModel || null,
              provider_connection_id: selectedConnection || null,
              third_party_disclosure_ack: disclosure,
            },
            "Preferences saved.",
          )}
          className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {busy ? "Saving…" : "Save preferences"}
        </button>
      </section>
    </div>
  );
}
