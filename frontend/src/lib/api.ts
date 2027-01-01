import type { ApiEnvelope, ApiErrorBody } from "./types";

const TOKEN_KEY = "buildwise.access_token";

export class ApiClientError extends Error {
  code: string;
  status: number;
  recoveryAction: string;
  details: Record<string, unknown>;
  requestId?: string;

  constructor(status: number, body: ApiErrorBody, requestId?: string) {
    super(body.message || "Request failed");
    this.name = "ApiClientError";
    this.status = status;
    this.code = body.code;
    this.recoveryAction = body.recovery_action;
    this.details = body.details || {};
    this.requestId = requestId;
  }
}

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.sessionStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  if (typeof window !== "undefined") window.sessionStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  if (typeof window !== "undefined") window.sessionStorage.removeItem(TOKEN_KEY);
}

export async function apiRequest<T>(
  path: string,
  options: { method?: string; body?: unknown; signal?: AbortSignal } = {},
): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (options.body !== undefined) headers["Content-Type"] = "application/json";

  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      method: options.method || "GET",
      headers,
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
      signal: options.signal,
      cache: "no-store",
    });
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    throw new ApiClientError(0, {
      code: "NETWORK_FAILURE",
      message: "Cannot reach the BuildWise API. Check your connection and try again.",
      recovery_action: "RETRY_LATER",
      details: {},
    });
  }

  let envelope: ApiEnvelope<T> | null = null;
  try {
    envelope = (await response.json()) as ApiEnvelope<T>;
  } catch {
    throw new ApiClientError(response.status, {
      code: "PROVIDER_RESPONSE_INVALID",
      message: "The API returned an unreadable response.",
      recovery_action: "CONTACT_SUPPORT",
      details: {},
    });
  }
  if (!response.ok || envelope.error) {
    throw new ApiClientError(
      response.status,
      envelope.error || {
        code: "UNKNOWN_ERROR",
        message: "Request failed",
        recovery_action: "NONE",
        details: {},
      },
      envelope.meta?.request_id,
    );
  }
  return envelope.data;
}

export async function* streamAIRequest(
  body: Record<string, unknown>,
  signal?: AbortSignal,
): AsyncGenerator<Record<string, unknown>> {
  const headers: Record<string, string> = {
    Accept: "text/event-stream",
    "Content-Type": "application/json",
  };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch("/api/v1/ai/requests/stream", {
    method: "POST",
    headers,
    body: JSON.stringify(body),
    signal,
    cache: "no-store",
  });
  if (!response.ok) {
    let err: ApiErrorBody = {
      code: "STREAM_FAILED",
      message: "Streaming request failed",
      recovery_action: "NONE",
      details: {},
    };
    try {
      const parsed = (await response.json()) as ApiEnvelope<null>;
      if (parsed.error) err = parsed.error;
    } catch {
      /* keep default */
    }
    throw new ApiClientError(response.status, err);
  }
  if (!response.body) return;
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split("\n\n");
    buffer = frames.pop() || "";
    for (const frame of frames) {
      const line = frame.split("\n").find((l) => l.startsWith("data:"));
      if (!line) continue;
      try {
        yield JSON.parse(line.slice(5).trim()) as Record<string, unknown>;
      } catch {
        /* ignore malformed frame */
      }
    }
  }
}

export const RECOVERY_MESSAGES: Record<string, string> = {
  INVALID_CREDENTIALS: "Your API key was rejected. Update or rotate the key in Provider Configuration.",
  CREDENTIAL_EXPIRED: "Your provider credential expired. Rotate the API key.",
  PROVIDER_RATE_LIMITED: "The external provider rate-limited this request. Retry shortly.",
  PROVIDER_UNAVAILABLE: "The provider is temporarily unavailable. Deterministic tools still work.",
  PROVIDER_TIMEOUT: "The provider timed out. Retry or choose a different model.",
  UNSUPPORTED_CAPABILITY: "That model does not support this task. Choose a supported model.",
  MANAGED_QUOTA_EXHAUSTED: "BuildWise-Managed AI credits are exhausted. Your saved BYOAI key is never used automatically.",
  RATE_LIMIT_EXCEEDED: "Too many requests in the current window. Wait and retry.",
  MODEL_UNHEALTHY: "This model is temporarily disabled by health checks. An administrator can re-enable it.",
  MODE_SWITCH_CONSENT_REQUIRED: "Switching billing modes requires your explicit confirmation.",
  CONFIRMATION_REQUIRED: "Review and confirm the proposed change before it is applied.",
  SSRF_BLOCKED: "That endpoint is blocked for security reasons. Use HTTPS and a public host, or an approved local endpoint.",
  NETWORK_FAILURE: "Cannot reach the API. Check your network or start the backend server.",
};
