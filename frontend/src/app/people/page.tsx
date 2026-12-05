import Link from "next/link";
import { AddPersonForm } from "@/components/PersonForms";
import {
  cadenceText,
  getRelationships,
  HEALTH_BADGES,
  HEALTH_LABELS,
  relativeDay,
  type HealthStatus,
} from "@/lib/intelligence";
import { viewerTimeZone } from "@/lib/timezone";

export const dynamic = "force-dynamic";

const FILTERS: { status?: HealthStatus; label: string }[] = [
  { label: "Everyone" },
  { status: "overdue", label: "Overdue" },
  { status: "due_soon", label: "Due soon" },
];

export default async function PeoplePage({ searchParams }: { searchParams: Promise<{ status?: string }> }) {
  const params = await searchParams;
  const status = FILTERS.find((f) => f.status === params.status)?.status;
  const tz = await viewerTimeZone();
  const now = new Date();
  const res = await getRelationships(tz);
  const all = res.ok ? res.data.items : [];
  const shown = status ? all.filter((r) => r.status === status) : all;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>People</h1>
          <p className="muted">
            Who you know, when you were last in touch, and who is due for a catch-up. Emails and meetings with them are
            counted automatically.
          </p>
        </div>
      </div>

      <section className="card">
        <AddPersonForm />
      </section>

      <div className="tabs" role="tablist">
        {FILTERS.map((f) => (
          <Link
            key={f.label}
            href={f.status ? `/people?status=${f.status}` : "/people"}
            className={status === f.status ? "tab active" : "tab"}
            aria-current={status === f.status ? "page" : undefined}
          >
            {f.label}
            {f.status && res.ok && res.data.counts[f.status] ? ` (${res.data.counts[f.status]})` : ""}
          </Link>
        ))}
      </div>

      <section className="card">
        {!res.ok ? (
          <p className="error">{res.error}</p>
        ) : shown.length === 0 ? (
          <p className="muted">
            {status ? "Nobody here." : "No people yet. Add someone above; their emails and meetings will be matched."}
          </p>
        ) : (
          <ul className="inbox-list">
            {shown.map((r) => (
              <li key={r.person_id} className="inbox-row" data-testid="person">
                <span className={`badge ${HEALTH_BADGES[r.status]}`}>{HEALTH_LABELS[r.status]}</span>
                <div className="inbox-main">
                  <Link href={`/people/${r.person_id}`} className="inbox-title">
                    {r.name}
                  </Link>
                  <div className="task-meta">
                    {r.last_contact_at
                      ? `Last in touch ${r.days_since !== null && r.days_since > 1 ? `${r.days_since} days ago` : relativeDay(r.last_contact_at, now, tz)}`
                      : "No contact yet"}
                    {" · "}
                    {cadenceText(r)}
                    {r.next_meeting_at ? ` · meeting ${relativeDay(r.next_meeting_at, now, tz)}` : ""}
                    {r.owed_by_me ? ` · you owe ${r.owed_by_me}` : ""}
                    {r.owed_to_me ? ` · owed to you ${r.owed_to_me}` : ""}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
