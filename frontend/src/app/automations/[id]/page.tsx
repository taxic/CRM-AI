import Link from "next/link";
import { AutomationForm } from "@/components/AutomationForm";
import { DeleteButton } from "@/components/DeleteButton";
import { getAssistantStatus } from "@/lib/assistant";
import { automationRuns, getAutomation, JOB_STATUS_LABELS } from "@/lib/automation";
import { formatInstant, timeZoneNames } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";
import { deleteAutomation, runAutomationNow } from "../actions";

export const dynamic = "force-dynamic";

export default async function AutomationPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ queued?: string; saved?: string }>;
}) {
  const { id } = await params;
  const flags = await searchParams;
  const tz = await viewerTimeZone();
  const [res, runsRes, assistantRes] = await Promise.all([getAutomation(id), automationRuns(id), getAssistantStatus()]);
  if (!res.ok) {
    return (
      <section className="card">
        <p className="error">{res.status === 404 ? "This automation no longer exists." : res.error}</p>
        <Link href="/automations">Back</Link>
      </section>
    );
  }
  const a = res.data;
  const when = (iso: string) => formatInstant(iso, tz, { dateStyle: "medium", timeStyle: "short" });

  return (
    <>
      <div className="page-head">
        <div>
          <Link href="/automations" className="small">
            ← Automations
          </Link>
          <h1>{a.name}</h1>
          <p className="muted small">
            {a.schedule_text} ({a.timezone}) ·{" "}
            {a.next_run_at ? `next run ${when(a.next_run_at)}` : a.enabled ? "not scheduled" : "off"}
          </p>
        </div>
        <form action={runAutomationNow} className="page-actions">
          <input type="hidden" name="id" value={a.id} />
          <input type="hidden" name="return_to" value="detail" />
          <button className="button">Run now</button>
        </form>
      </div>
      {flags.queued ? (
        <p className="card small" role="status">
          Queued. The result goes to your <Link href="/inbox">inbox</Link> within a minute.
        </p>
      ) : null}
      {flags.saved ? (
        <p className="card small" role="status">
          Saved.
        </p>
      ) : null}

      <section className="card">
        <AutomationForm
          values={{
            id: a.id,
            name: a.name,
            enabled: a.enabled,
            schedule: a.schedule,
            time_of_day: a.time_of_day ?? "08:00",
            weekdays: a.weekdays,
            interval_minutes: a.interval_minutes ?? 60,
            timezone: a.timezone,
            action: a.action,
            message: a.message,
          }}
          timeZones={timeZoneNames()}
          assistantReady={assistantRes.ok && Boolean(assistantRes.data.model)}
        />
      </section>

      <section className="card">
        <h2>Recent runs</h2>
        {!runsRes.ok ? (
          <p className="error">{runsRes.error}</p>
        ) : runsRes.data.items.length === 0 ? (
          <p className="muted">It has not run yet.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>When</th>
                <th>Result</th>
                <th>Details</th>
              </tr>
            </thead>
            <tbody>
              {runsRes.data.items.map((r) => (
                <tr key={r.id} data-testid="run">
                  <td>{when(r.started_at)}</td>
                  <td>
                    <span
                      className={`badge ${r.status === "succeeded" ? "badge-good" : r.status === "failed" ? "badge-bad" : "badge-warn"}`}
                    >
                      {JOB_STATUS_LABELS[r.status]}
                    </span>
                    {r.attempt > 1 ? <span className="muted small"> attempt {r.attempt}</span> : null}
                  </td>
                  <td className={r.error ? "error small" : "small"}>{r.error ?? r.summary}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <DeleteButton
        action={deleteAutomation}
        id={a.id}
        returnTo="/automations"
        label="Delete automation"
        note="Its past results stay in your inbox."
      />
    </>
  );
}
