"use client";

export function ConfirmationCard({
  title,
  description,
  confirmationId,
  onConfirm,
  onCancel,
  busy = false,
}: {
  title: string;
  description: string;
  confirmationId: string;
  onConfirm: () => void;
  onCancel: () => void;
  busy?: boolean;
}) {
  return (
    <div
      role="region"
      aria-label="Confirmation required"
      className="rounded-lg border border-amber-300 bg-amber-50 p-4"
    >
      <h3 className="text-sm font-semibold text-amber-950">{title}</h3>
      <p className="mt-1 text-sm text-amber-900">{description}</p>
      <p className="mt-2 text-xs font-mono text-amber-800">confirmation_id: {confirmationId}</p>
      <div className="mt-3 flex gap-2">
        <button
          type="button"
          disabled={busy}
          onClick={onConfirm}
          className="rounded-md bg-amber-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-amber-800 disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-700"
        >
          {busy ? "Applying…" : "Confirm & apply"}
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={onCancel}
          className="rounded-md border border-amber-400 bg-white px-3 py-1.5 text-sm font-medium text-amber-900 hover:bg-amber-100 disabled:opacity-50"
        >
          Cancel
        </button>
      </div>
    </div>
  );
}
