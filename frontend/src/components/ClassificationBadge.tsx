export function ClassificationBadge({ classification }: { classification: string }) {
  const styles: Record<string, string> = {
    PRELIMINARY: "bg-amber-100 text-amber-900 border-amber-300",
    DETAILED: "bg-sky-100 text-sky-900 border-sky-300",
    PROFESSIONALLY_REVIEWED: "bg-emerald-100 text-emerald-900 border-emerald-300",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold ${styles[classification] || styles.PRELIMINARY}`}
    >
      {classification.replaceAll("_", " ")}
    </span>
  );
}
