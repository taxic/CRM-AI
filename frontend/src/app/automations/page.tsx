import Link from "next/link";
import { AutomationForm } from "@/components/AutomationForm";
import { WorkerBanner } from "@/components/WorkerBanner";
import { getAssistantStatus } from "@/lib/assistant";
import { ACTION_LABELS, getWorker, JOB_STATUS_LABELS, listAutomations, type Automation } from "@/lib/automation";
import { formatInstant, timeZoneNames } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";
import { runAutomationNow, toggleAutomation } from "./actions";

export const dynamic = "force-dynamic";

export default async function AutomationsPage({ searchParams }: { searchParams: Promise<{ queued?: string }> }) {
  const params = await searchParams;
  const tz = await viewerTimeZone();
  const [listRes, workerRes, assistantRes] = await Promise.all([listAutomations(), getWorker(), getAssistantStatus()]);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Automations</h1>
          <p className="muted">
            Things that happen on a schedule: a reminder you always need, or a question the assistant answers for you
            every morning.
          </p>
        </div>
      </div>

      {workerRes.ok ? <WorkerBanner worker={workerRes.data} /> : null}
      {params.queued ? (
        <p className="card small" role="status">
          Queued. The worker runs it within {workerRes.ok ? workerRes.data.tick_seconds : 30} seconds; the result goes to
          your <Link href="/inbox">inbox</Link>.
        </p>
      ) : null}

      <section className="card">
        {!listRes.ok ? (
          <p className="error">{listRes.error}</p>
        ) : listRes.data.items.length === 0 ? (
          <p className="muted">No automations yet. Add one below.</p>
        ) : (
          <ul className="inbox-list">
            {listRes.data.items.map((a) => (
              <AutomationRow key={a.id} a={a} tz={tz} />
            ))}
          </ul>
        )}
      </section>

      <section className="card">
        <h2>New automation</h2>
        <AutomationForm
          values={{
            name: "",
            enabled: true,
            schedule: "daily",
            time_of_day: "08:00",
            weekdays: [0, 1, 2, 3, 4],
            interval_minutes: 60,
            timezone: tz,
            action: "assistant",
            message: "",
          }}
          timeZones={timeZoneNames()}
          assistantReady={assistantRes.ok && Boolean(assistantRes.data.model)}
        />
      </section>
    </>
  );
}

function AutomationRow({ a, tz }: { a: Automation; tz: string }) {
  return (
    <li className={`inbox-row${a.enabled ? "" : " disabled"}`} data-testid="automation">
      <span className={`badge ${a.enabled ? "badge-good" : "badge-muted"}`}>{a.enabled ? "On" : "Off"}</span>
      <div className="inbox-main">
        <Link href={`/automations/${a.id}`} className="inbox-title">
          {a.name}
        </Link>
        <div className="task-meta">
          {a.schedule_text} ({a.timezone}) · {ACTION_LABELS[a.action]}
        </div>
        <div className="task-meta">
          {a.next_run_at
            ? `Next: ${formatInstant(a.next_run_at, tz, { dateStyle: "medium", timeStyle: "short" })}`
            : "Not scheduled"}
          {a.last_status ? (
            <>
              {" · Last: "}
              <span className={a.last_status === "succeeded" ? "" : "error"}>{JOB_STATUS_LABELS[a.last_status]}</span>
            </>
          ) : null}
        </div>
        {a.last_error && a.last_status !== "succeeded" ? <div className="error small">{a.last_error}</div> : null}
      </div>
      <div className="row-actions">
        <form action={runAutomationNow}>
          <input type="hidden" name="id" value={a.id} />
          <button className="button small">Run now</button>
        </form>
        <form action={toggleAutomation}>
          <input type="hidden" name="id" value={a.id} />
          <input type="hidden" name="enabled" value={a.enabled ? "false" : "true"} />
          <button className="button small">{a.enabled ? "Turn off" : "Turn on"}</button>
        </form>
      </div>
    </li>
  );
}
