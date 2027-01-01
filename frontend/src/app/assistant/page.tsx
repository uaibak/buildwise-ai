"use client";

import { useCallback, useEffect, useState } from "react";
import { apiRequest, streamAIRequest } from "@/lib/api";
import type { AIPreferences, ToolSpec } from "@/lib/types";
import { ClassificationBadge } from "@/components/ClassificationBadge";
import { ConfirmationCard } from "@/components/ConfirmationCard";
import { ErrorPanel } from "@/components/ErrorPanel";

interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  classification?: string;
  disclaimer?: string;
  provider?: string;
  mode?: string;
  thirdPartyDisclosed?: boolean;
  pendingConfirmationId?: string | null;
}

export default function AssistantPage() {
  const [message, setMessage] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [prefs, setPrefs] = useState<AIPreferences | null>(null);
  const [tools, setTools] = useState<ToolSpec[]>([]);
  const [area, setArea] = useState("10");
  const [unit, setUnit] = useState("marla");
  const [floors, setFloors] = useState("2");
  const [streaming, setStreaming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [p, t] = await Promise.all([
        apiRequest<AIPreferences>("/ai/preferences"),
        apiRequest<ToolSpec[]>("/construction/tools"),
      ]);
      setPrefs(p);
      setTools(t);
    } catch (e) {
      setError(e);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function send(text: string, confirmTools = false, confirmationId?: string) {
    if (!text.trim() || streaming) return;
    setError(null);
    setNotice(null);
    setMessages((prev) => [...prev, { role: "user", content: text }]);
    if (!confirmTools) {
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: "",
          classification: "PRELIMINARY",
          provider: prefs?.provider_type,
          mode: prefs?.mode,
          thirdPartyDisclosed: prefs?.mode === "BYOAI",
        },
      ]);
    }
    setStreaming(true);
    try {
      const events = streamAIRequest({
        message: text,
        confirm_tools: confirmTools,
        confirmation_id: confirmationId || null,
      });
      let accumulated = "";
      let pendingId: string | null = null;
      let lastEvent: Record<string, unknown> | null = null;
      for await (const event of events) {
        lastEvent = event;
        if (event.type === "text_delta" && typeof event.text_delta === "string") {
          accumulated += event.text_delta;
          setMessages((prev) => {
            const next = [...prev];
            next[next.length - 1] = {
              ...next[next.length - 1],
              content: accumulated,
              classification: "PRELIMINARY",
              disclaimer:
                "AI-generated estimates are preliminary and are not certified engineering assessments.",
            };
            return next;
          });
        }
        if (event.type === "error" && event.error) {
          const err = event.error as { code?: string; message?: string };
          throw Object.assign(new Error(err.message || "Provider stream error"), {
            code: err.code || "STREAM_ERROR",
          });
        }
        if (event.type === "confirmation" && event.data) {
          const data = event.data as Record<string, unknown>;
          if (typeof data.confirmation_id === "string") pendingId = data.confirmation_id;
        }
        if (event.type === "tool_result" && event.data) {
          accumulated += `\n${JSON.stringify(event.data, null, 2)}`;
          setMessages((prev) => {
            const next = [...prev];
            next[next.length - 1] = { ...next[next.length - 1], content: accumulated };
            return next;
          });
        }
        if (event.type === "done" && event.data) {
          const data = event.data as Record<string, unknown>;
          if (typeof data.pending_confirmation_id === "string") {
            pendingId = data.pending_confirmation_id;
          }
        }
      }
      if (lastEvent && !accumulated) {
        const data = lastEvent.data as Record<string, unknown> | undefined;
        if (data && typeof data.content === "string") {
          accumulated = data.content;
          pendingId = (data.pending_confirmation_id as string) || null;
        }
      }
      if (pendingId) {
        setMessages((prev) => {
          const next = [...prev];
          next[next.length - 1] = {
            ...next[next.length - 1],
            content: accumulated || "A change requires your explicit confirmation before it can be applied.",
            pendingConfirmationId: pendingId,
          };
          return next;
        });
      }
    } catch (e) {
      setError(e);
      setMessages((prev) => prev.filter((m) => m.content !== "" || m.role === "user"));
    } finally {
      setStreaming(false);
    }
  }

  async function runDeterministicTool(toolName: string, args: Record<string, unknown>) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const first = await apiRequest<Record<string, unknown>>(
        `/construction/tools/${toolName}`,
        { method: "POST", body: { arguments: args } },
      );
      setNotice(`${toolName}: ${JSON.stringify(first, null, 2)}`);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  const pending = [...messages].reverse().find((m) => m.pendingConfirmationId);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Construction AI Assistant</h1>
          <p className="mt-1 text-sm text-slate-600">
            Streaming project-aware assistance with shared deterministic construction intelligence.
          </p>
        </div>
        <div className="flex flex-wrap gap-2 text-xs">
          <span className="rounded-full bg-slate-200 px-3 py-1 font-semibold">Mode: {prefs?.mode || "—"}</span>
          <span className="rounded-full bg-slate-200 px-3 py-1 font-semibold">Provider: {prefs?.provider_type || "—"}</span>
          <ClassificationBadge classification="PRELIMINARY" />
        </div>
      </div>

      <ErrorPanel error={error} />
      {notice && (
        <pre role="status" className="max-h-72 overflow-auto rounded-lg bg-slate-900 p-4 text-xs text-slate-100">
          {notice}
        </pre>
      )}

      <section className="rounded-xl border border-slate-200 bg-white p-4">
        <div aria-live="polite" className="space-y-4">
          {messages.length === 0 && (
            <p className="text-sm text-slate-500">
              Ask about materials, BOQs, or estimates. All financial figures come from deterministic services, not the LLM.
            </p>
          )}
          {messages.map((m, i) => (
            <div key={i} className={`rounded-lg p-3 text-sm ${m.role === "user" ? "bg-indigo-50 text-indigo-950" : "bg-slate-50 text-slate-900"}`}>
              <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
                {m.role}{m.mode ? ` · ${m.mode}` : ""}{m.provider ? ` · ${m.provider}` : ""}
                {m.thirdPartyDisclosed ? " · third-party data disclosure" : ""}
              </p>
              <p className="whitespace-pre-wrap">{m.content || (streaming ? "…" : "")}</p>
              {m.disclaimer && <p className="mt-2 text-xs italic text-amber-800">{m.disclaimer}</p>}
            </div>
          ))}
        </div>

        {pending?.pendingConfirmationId && (
          <div className="mt-4">
            <ConfirmationCard
              title="Apply proposed construction change?"
              description="The state-changing tool will only execute after you confirm. No data is changed yet."
              confirmationId={pending.pendingConfirmationId}
              busy={streaming}
              onCancel={() =>
                setMessages((prev) =>
                  prev.map((m) => ({ ...m, pendingConfirmationId: null })),
                )
              }
              onConfirm={() => {
                const id = pending.pendingConfirmationId!;
                setMessages((prev) => prev.map((m) => ({ ...m, pendingConfirmationId: null })));
                void send("Apply confirmed construction change", true, id);
              }}
            />
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            const text = message;
            setMessage("");
            void send(text);
          }}
          className="mt-4 flex gap-2"
        >
          <label htmlFor="assistantMessage" className="sr-only">Message</label>
          <input
            id="assistantMessage"
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            placeholder="e.g. Recommend materials for a 10 marla 2-floor house in Lahore"
            className="flex-1 rounded-md border border-slate-300 px-3 py-2 text-sm"
          />
          <button
            type="submit"
            disabled={streaming || !message.trim()}
            className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            {streaming ? "Streaming…" : "Send"}
          </button>
        </form>
      </section>

      <section className="space-y-3 rounded-xl border border-slate-200 bg-white p-6">
        <h2 className="text-lg font-semibold">Deterministic construction tools</h2>
        <p className="text-sm text-slate-600">
          These run on the server without any AI provider — available even during provider outages.
          {tools.length > 0 ? ` ${tools.length} allowlisted tools.` : ""}
        </p>
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label htmlFor="area" className="block text-xs font-medium">Area</label>
            <input id="area" value={area} onChange={(e) => setArea(e.target.value)} className="mt-1 w-24 rounded border border-slate-300 px-2 py-1.5 text-sm" />
          </div>
          <div>
            <label htmlFor="unit" className="block text-xs font-medium">Unit</label>
            <select id="unit" value={unit} onChange={(e) => setUnit(e.target.value)} className="mt-1 rounded border border-slate-300 px-2 py-1.5 text-sm">
              <option value="marla">marla</option>
              <option value="kanal">kanal</option>
              <option value="sq_ft">sq_ft</option>
              <option value="sq_m">sq_m</option>
            </select>
          </div>
          <div>
            <label htmlFor="floors" className="block text-xs font-medium">Floors</label>
            <input id="floors" type="number" min={1} max={30} value={floors} onChange={(e) => setFloors(e.target.value)} className="mt-1 w-20 rounded border border-slate-300 px-2 py-1.5 text-sm" />
          </div>
          <button
            type="button"
            disabled={busy}
            onClick={() => void runDeterministicTool("calculate_construction_quantities", {
              area: Number(area), area_unit: unit, floors: Number(floors),
            })}
            className="rounded-md bg-slate-900 px-3 py-2 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
          >
            Calculate quantities
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void runDeterministicTool("get_material_catalogue", {})}
            className="rounded-md border border-slate-300 px-3 py-2 text-sm font-medium hover:bg-slate-50 disabled:opacity-50"
          >
            View catalogue
          </button>
        </div>
      </section>
    </div>
  );
}
