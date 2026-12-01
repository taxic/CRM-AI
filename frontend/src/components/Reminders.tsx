import { deleteReminder, setReminderStatus } from "@/app/reminders/actions";
import { AddReminderForm } from "@/components/AddReminderForm";
import { remindersFor, type Reminder } from "@/lib/automation";
import { formatInstant } from "@/lib/time";

/** The reminders of a task or event, with a form to add one. */
export async function Reminders({
  entityType,
  entityId,
  tz,
  hint,
}: {
  entityType: "task" | "event";
  entityId: string;
  tz: string;
  hint: string;
}) {
  const res = await remindersFor(entityId);
  // Everything still to come, plus the last few that were sent or cancelled.
  const all = res.ok ? res.data.items : [];
  const items = [
    ...all.filter((r) => r.status === "scheduled"),
    ...all.filter((r) => r.status !== "scheduled").slice(-5),
  ];
  return (
    <section className="card" aria-label="Reminders">
      <h2>Reminders</h2>
      <p className="muted small">{hint}</p>
      {!res.ok ? <p className="error">{res.error}</p> : null}
      {items.length ? (
        <ul className="inbox-list">
          {items.map((r) => (
            <ReminderRow key={r.id} r={r} tz={tz} />
          ))}
        </ul>
      ) : null}
      <AddReminderForm entityType={entityType} entityId={entityId} timezone={tz} />
    </section>
  );
}

function ReminderRow({ r, tz }: { r: Reminder; tz: string }) {
  const label = { scheduled: "Scheduled", sent: "Sent", cancelled: "Cancelled" }[r.status];
  return (
    <li className="inbox-row" data-testid="reminder">
      <span className={`badge ${r.status === "scheduled" ? "badge-good" : "badge-muted"}`}>{label}</span>
      <div className="inbox-main">
        <span>{formatInstant(r.remind_at, tz, { dateStyle: "medium", timeStyle: "short" })}</span>
        <div className="task-meta">
          {r.source === "auto" ? "Automatic" : r.origin === "assistant" ? "Set by the assistant" : "Added by you"}
          {r.note ? ` · ${r.note}` : ""}
        </div>
      </div>
      <div className="row-actions">
        {r.status === "scheduled" ? (
          <form action={setReminderStatus}>
            <input type="hidden" name="id" value={r.id} />
            <input type="hidden" name="status" value="cancelled" />
            <button className="button small">Cancel</button>
          </form>
        ) : r.status === "cancelled" ? (
          <form action={setReminderStatus}>
            <input type="hidden" name="id" value={r.id} />
            <input type="hidden" name="status" value="scheduled" />
            <button className="button small">Restore</button>
          </form>
        ) : null}
        {r.source === "custom" ? (
          <form action={deleteReminder}>
            <input type="hidden" name="id" value={r.id} />
            <button className="button small" aria-label="Delete reminder">
              Delete
            </button>
          </form>
        ) : null}
      </div>
    </li>
  );
}
