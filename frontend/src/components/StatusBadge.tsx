const LABELS: Record<string, string> = {
  ok: "OK",
  ready: "Ready",
  degraded: "Degraded",
  unavailable: "Unavailable",
  not_installed: "Not installed",
  not_configured: "Not configured",
  unknown: "Unknown",
  stale: "Not checking in",
  not_running: "Not running",
};

const TONES: Record<string, "good" | "warn" | "bad" | "muted"> = {
  ok: "good",
  ready: "good",
  degraded: "warn",
  not_installed: "warn",
  unavailable: "bad",
  not_configured: "muted",
  unknown: "muted",
  stale: "bad",
  not_running: "bad",
};

export function StatusBadge({ status }: { status: string }) {
  return (
    <span className={`badge badge-${TONES[status] ?? "muted"}`} data-status={status}>
      {LABELS[status] ?? status}
    </span>
  );
}
