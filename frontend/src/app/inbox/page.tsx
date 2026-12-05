import Link from "next/link";
import { WorkerBanner } from "@/components/WorkerBanner";
import {
  getWorker,
  KIND_LABELS,
  listApprovals,
  listNotifications,
  notificationHref,
  snoozeOptions,
  type Approval,
  type InboxView,
  type Notification,
} from "@/lib/automation";
import { recordHref } from "@/lib/memory";
import { formatInstant } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";
import { decideApproval, markAllRead, markNotification, snoozeNotification } from "./actions";

export const dynamic = "force-dynamic";

const VIEWS: { view: InboxView; label: string }[] = [
  { view: "active", label: "Inbox" },
  { view: "snoozed", label: "Snoozed" },
  { view: "dismissed", label: "Dismissed" },
];

export default async function InboxPage({
  searchParams,
}: {
  searchParams: Promise<{ view?: string; error?: string }>;
}) {
  const params = await searchParams;
  const view: InboxView = VIEWS.some((v) => v.view === params.view) ? (params.view as InboxView) : "active";
  const tz = await viewerTimeZone();
  const now = new Date();
  const [itemsRes, approvalsRes, decidedRes, workerRes] = await Promise.all([
    listNotifications(view),
    listApprovals("pending"),
    listApprovals("all"),
    getWorker(),
  ]);
  const pending = approvalsRes.ok ? approvalsRes.data.items : [];
  const decided = decidedRes.ok ? decidedRes.data.items.filter((a) => a.status !== "pending").slice(0, 5) : [];
  const items = itemsRes.ok ? itemsRes.data.items : [];
  // Approval requests are shown in their own section with the buttons.
  const shown = items.filter((n) => n.kind !== "approval" || view !== "active");

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Inbox</h1>
          <p className="muted">Reminders, results of your automations, and changes waiting for your approval.</p>
        </div>
        {view === "active" && items.some((n) => n.status === "unread") ? (
          <form action={markAllRead} className="page-actions">
            <button className="button small">Mark all read</button>
          </form>
        ) : null}
      </div>

      {workerRes.ok ? <WorkerBanner worker={workerRes.data} /> : null}
      {params.error ? <p className="error card">{params.error}</p> : null}

      {pending.length ? (
        <section className="card approvals" aria-label="Waiting for approval">
          <h2>
            Waiting for your approval <span className="badge badge-warn">{pending.length}</span>
          </h2>
          <p className="muted small">
            The assistant proposed these. Nothing changes until you approve, and once everything from one request is
            decided, the assistant carries on with it.
          </p>
          <ul className="inbox-list">
            {pending.map((a) => (
              <ApprovalRow key={a.id} approval={a} tz={tz} />
            ))}
          </ul>
        </section>
      ) : null}

      <div className="tabs" role="tablist">
        {VIEWS.map((v) => (
          <Link
            key={v.view}
            href={v.view === "active" ? "/inbox" : `/inbox?view=${v.view}`}
            className={view === v.view ? "tab active" : "tab"}
            aria-current={view === v.view ? "page" : undefined}
          >
            {v.label}
          </Link>
        ))}
      </div>

      <section className="card">
        {!itemsRes.ok ? (
          <p className="error">{itemsRes.error}</p>
        ) : shown.length === 0 ? (
          <p className="muted">
            {view === "active"
              ? "Nothing new. Reminders for due tasks and upcoming events will show up here."
              : view === "snoozed"
                ? "Nothing snoozed."
                : "Nothing dismissed."}
          </p>
        ) : (
          <ul className="inbox-list">
            {shown.map((n) => (
              <NotificationRow key={n.id} n={n} tz={tz} now={now} view={view} />
            ))}
          </ul>
        )}
      </section>

      {decided.length && view === "active" ? (
        <section className="card">
          <h2>Recent decisions</h2>
          <ul className="inbox-list">
            {decided.map((a) => {
              const href = recordHref(a.entity_type, a.entity_id);
              return (
                <li key={a.id} className="inbox-row" data-testid="decided">
                  <span className={`badge ${a.status === "approved" ? "badge-good" : a.status === "failed" ? "badge-bad" : "badge-muted"}`}>
                    {a.status === "approved" ? "Approved" : a.status === "failed" ? "Failed" : "Rejected"}
                  </span>
                  <div className="inbox-main">
                    {href ? <Link href={href}>{a.result_summary ?? a.summary}</Link> : <span>{a.result_summary ?? a.summary}</span>}
                    {a.error ? <div className="error small">{a.error}</div> : null}
                    {a.decided_at ? (
                      <div className="task-meta">
                        {formatInstant(a.decided_at, tz, { dateStyle: "medium", timeStyle: "short" })}
                      </div>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ul>
        </section>
      ) : null}
    </>
  );
}

function ApprovalRow({ approval, tz }: { approval: Approval; tz: string }) {
  return (
    <li className="inbox-row unread" data-testid="approval">
      <span className="badge badge-warn">Proposed</span>
      <div className="inbox-main">
        <strong>{approval.summary}</strong>
        <div className="task-meta">
          {formatInstant(approval.created_at, tz, { dateStyle: "medium", timeStyle: "short" })}
          {approval.conversation_id ? (
            <>
              {" · "}
              <Link href={`/assistant?c=${approval.conversation_id}`}>see the assistant run</Link>
            </>
          ) : null}
          {approval.automation_id ? (
            <>
              {" · "}
              <Link href={`/automations/${approval.automation_id}`}>automation</Link>
            </>
          ) : null}
        </div>
      </div>
      <div className="row-actions">
        <form action={decideApproval}>
          <input type="hidden" name="id" value={approval.id} />
          <input type="hidden" name="decision" value="approve" />
          <button className="button small primary">Approve</button>
        </form>
        <form action={decideApproval}>
          <input type="hidden" name="id" value={approval.id} />
          <input type="hidden" name="decision" value="reject" />
          <button className="button small">Reject</button>
        </form>
      </div>
    </li>
  );
}

function NotificationRow({ n, tz, now, view }: { n: Notification; tz: string; now: Date; view: InboxView }) {
  const href = notificationHref(n);
  const unread = n.status === "unread";
  return (
    <li className={`inbox-row${unread ? " unread" : ""}`} data-testid="notification">
      <span className={`badge badge-kind-${n.kind}`}>{KIND_LABELS[n.kind]}</span>
      <div className="inbox-main">
        {href ? (
          <Link href={href} className="inbox-title">
            {n.title}
          </Link>
        ) : (
          <span className="inbox-title">{n.title}</span>
        )}
        {n.body ? <div className="inbox-body">{n.body}</div> : null}
        <div className="task-meta">
          {formatInstant(n.created_at, tz, { dateStyle: "medium", timeStyle: "short" })}
          {view === "snoozed" && n.snoozed_until
            ? ` · back ${formatInstant(n.snoozed_until, tz, { dateStyle: "medium", timeStyle: "short" })}`
            : ""}
        </div>
      </div>
      <div className="row-actions">
        {view !== "dismissed" ? (
          <>
            <form action={markNotification}>
              <input type="hidden" name="id" value={n.id} />
              <input type="hidden" name="op" value={unread ? "read" : "unread"} />
              <button className="button small">{unread ? "Mark read" : "Mark unread"}</button>
            </form>
            <form action={snoozeNotification} className="snooze">
              <input type="hidden" name="id" value={n.id} />
              <select name="until" aria-label="Snooze for" defaultValue="">
                <option value="" disabled>
                  Snooze…
                </option>
                {snoozeOptions(now, tz).map((o) => (
                  <option key={o.label} value={o.until}>
                    {o.label}
                  </option>
                ))}
              </select>
              <button className="button small">Snooze</button>
            </form>
            <form action={markNotification}>
              <input type="hidden" name="id" value={n.id} />
              <input type="hidden" name="op" value="dismiss" />
              <button className="button small">Dismiss</button>
            </form>
          </>
        ) : (
          <form action={markNotification}>
            <input type="hidden" name="id" value={n.id} />
            <input type="hidden" name="op" value="read" />
            <button className="button small">Restore</button>
          </form>
        )}
      </div>
    </li>
  );
}
