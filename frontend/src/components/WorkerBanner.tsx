import type { WorkerStatus } from "@/lib/automation";

/** Shown only when the background worker is not running. */
export function WorkerBanner({ worker }: { worker: WorkerStatus }) {
  if (worker.status === "ok") return null;
  return (
    <section className="card model-banner warn" role="status" data-testid="worker-banner">
      <div>
        <strong>The background worker is not running.</strong>
        <p className="small muted">
          {worker.detail ??
            "Reminders, automations and approvals from scheduled runs are paused until it runs."}
        </p>
      </div>
    </section>
  );
}
