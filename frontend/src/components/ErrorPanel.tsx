"use client";

import { ApiClientError, RECOVERY_MESSAGES } from "@/lib/api";

export function ErrorPanel({
  error,
  onRetry,
}: {
  error: unknown;
  onRetry?: () => void;
}) {
  if (!error) return null;
  const apiError = error instanceof ApiClientError ? error : null;
  const code = apiError?.code || "UNKNOWN_ERROR";
  const message = apiError?.message || (error instanceof Error ? error.message : "Something went wrong");
  const guidance = RECOVERY_MESSAGES[code];
  const retryAfter = apiError?.details?.retry_after_seconds;

  return (
    <div role="alert" className="rounded-lg border border-red-300 bg-red-50 p-4 text-sm text-red-900">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="font-semibold">{code.replaceAll("_", " ")}</p>
          <p className="mt-1">{message}</p>
          {guidance && <p className="mt-2 text-red-800">{guidance}</p>}
          {typeof retryAfter === "number" && (
            <p className="mt-1 text-xs">Retry after {retryAfter} seconds.</p>
          )}
          {apiError?.requestId && (
            <p className="mt-1 text-xs font-mono text-red-700">request_id: {apiError.requestId}</p>
          )}
        </div>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="shrink-0 rounded-md border border-red-400 bg-white px-3 py-1.5 font-medium text-red-800 hover:bg-red-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-red-600"
          >
            Retry
          </button>
        )}
      </div>
    </div>
  );
}
