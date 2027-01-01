"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { AIPreferences, ProviderConnection } from "@/lib/types";
import { ErrorPanel } from "@/components/ErrorPanel";

export default function OnboardingPage() {
  const [prefs, setPrefs] = useState<AIPreferences | null>(null);
  const [providers, setProviders] = useState<ProviderConnection[]>([]);
  const [error, setError] = useState<unknown>(null);

  async function load() {
    setError(null);
    try {
      const [p, list] = await Promise.all([
        apiRequest<AIPreferences>("/ai/preferences"),
        apiRequest<ProviderConnection[]>("/ai/providers"),
      ]);
      setPrefs(p);
      setProviders(list);
    } catch (e) {
      setError(e);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  return (
    <div className="space-y-8">
      <section>
        <h1 className="text-2xl font-bold tracking-tight">Choose how you access AI</h1>
        <p className="mt-2 max-w-3xl text-sm text-slate-600">
          Both modes share the exact same construction intelligence engine, deterministic BOQ calculations,
          catalogue, and quotation logic. BuildWise AI never switches between billing modes automatically.
        </p>
      </section>

      <ErrorPanel error={error} onRetry={() => void load()} />

      <div className="grid gap-5 md:grid-cols-2">
        <div className={`rounded-xl border p-6 ${prefs?.mode === "MANAGED" ? "border-indigo-500 bg-indigo-50/50" : "border-slate-200 bg-white"}`}>
          <h2 className="text-lg font-semibold">BuildWise-Managed AI</h2>
          <p className="mt-2 text-sm text-slate-600">
            Use AI credits billed through BuildWise. No personal API keys needed; provider credentials
            are stored and paid for by BuildWise. Monthly credit and token quotas apply.
          </p>
          <ul className="mt-4 list-disc space-y-1 pl-5 text-sm text-slate-700">
            <li>Credit-based usage with conservative pre-call checks</li>
            <li>Admin-managed model availability and health</li>
            <li>Never falls back to your saved BYOAI key when credits run out</li>
          </ul>
          <Link
            href="/settings?mode=MANAGED"
            className="mt-5 inline-block rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700"
          >
            Choose Managed AI
          </Link>
        </div>

        <div className={`rounded-xl border p-6 ${prefs?.mode === "BYOAI" ? "border-indigo-500 bg-indigo-50/50" : "border-slate-200 bg-white"}`}>
          <h2 className="text-lg font-semibold">Bring Your Own AI (BYOAI)</h2>
          <p className="mt-2 text-sm text-slate-600">
            Connect your own API key or a compatible endpoint (OpenAI, Anthropic, Gemini, Ollama,
            LM Studio, custom OpenAI-compatible). Keys are encrypted at rest and never sent to the browser.
          </p>
          <ul className="mt-4 list-disc space-y-1 pl-5 text-sm text-slate-700">
            <li>Minimum necessary project context is transmitted to your chosen third-party provider</li>
            <li>Explicit disclosure acknowledgment required</li>
            <li>Provider failures return an error — no silent switch to Managed AI</li>
          </ul>
          <Link
            href="/providers"
            className="mt-5 inline-block rounded-md border border-indigo-600 px-4 py-2 text-sm font-semibold text-indigo-700 hover:bg-indigo-50"
          >
            Configure a provider
          </Link>
        </div>
      </div>

      <div className="rounded-lg border border-slate-200 bg-white p-4 text-sm text-slate-600">
        <p className="font-semibold text-slate-800">Important: consumer subscriptions are not API access</p>
        <p className="mt-1">
          ChatGPT Plus, Claude Pro, and Gemini Advanced are consumer chat plans; they do not automatically
          grant third-party API keys. Use an official developer API key or a compatible local/self-hosted endpoint.
        </p>
        {prefs && (
          <p className="mt-3 text-xs">
            Current mode: <strong>{prefs.mode}</strong> · Saved connections: {providers.length}
          </p>
        )}
      </div>
    </div>
  );
}
