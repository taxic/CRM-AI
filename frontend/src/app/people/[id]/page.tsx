import Link from "next/link";
import { BackLink } from "@/components/BackLink";
import { notFound } from "next/navigation";
import { EditPersonForm } from "@/components/PersonForms";
import { SuggestionList } from "@/components/Suggestions";
import {
  cadenceText,
  getInsights,
  getPerson,
  HEALTH_BADGES,
  HEALTH_LABELS,
  relativeDay,
  type TimelineItem,
} from "@/lib/intelligence";
import { recordHref } from "@/lib/memory";
import { formatInstant } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";
import { archivePerson } from "../actions";

export const dynamic = "force-dynamic";

const KIND_WORDS: Record<string, string> = {
  email: "Email",
  meeting: "Meeting",
  call: "Call",
  message: "Message",
  note: "Note",
  other: "Contact",
};

export default async function PersonPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ error?: string }>;
}) {
  const { id } = await params;
  const { error } = await searchParams;
  const tz = await viewerTimeZone();
  const now = new Date();
  const [personRes, insightsRes] = await Promise.all([getPerson(id), getInsights(id, tz)]);
  if (!personRes.ok && personRes.status === 404) notFound();
  if (!personRes.ok || !insightsRes.ok) {
    return <p className="error card">{personRes.ok ? (insightsRes.ok ? "" : insightsRes.error) : personRes.error}</p>;
  }
  const person = personRes.data;
  const { relationship: r, timeline, upcoming_meetings, commitments, suggestions } = insightsRes.data;
  const here = `/people/${id}`;

  return (
    <>
      <div className="page-head">
        <div>
          <BackLink href="/people" />
          <h1>{person.name}</h1>
          <p className="muted">
            {[person.job_title, person.organization, person.email].filter(Boolean).join(" · ") || "No details yet"}
          </p>
        </div>
      </div>
      {error ? <p className="error card">{error}</p> : null}

      <section className="card" aria-label="Relationship">
        <h2>
          <span className={`badge ${HEALTH_BADGES[r.status]}`}>{HEALTH_LABELS[r.status]}</span> Keeping in touch
        </h2>
        <ul className="facts">
          <li>
            Last in touch:{" "}
            {r.last_contact_at
              ? `${r.days_since !== null && r.days_since > 1 ? `${r.days_since} days ago` : relativeDay(r.last_contact_at, now, tz)}${r.last_contact_title ? ` (${r.last_contact_title})` : ""}`
              : "never recorded"}
          </li>
          <li>Rhythm: {cadenceText(r)}</li>
          <li>Contacts in the last 90 days: {r.contacts_90d}</li>
          <li>
            Next meeting:{" "}
            {r.next_meeting_at
              ? formatInstant(r.next_meeting_at, tz, { dateStyle: "medium", timeStyle: "short" })
              : "none planned"}
          </li>
        </ul>
        {r.reasons.length ? <p className="small">{r.reasons.join(" · ")}</p> : null}
      </section>

      {suggestions.length ? (
        <section className="card" aria-label="Suggested follow-ups">
          <h2>Suggested follow-ups</h2>
          <SuggestionList items={suggestions} tz={tz} now={now} returnTo={here} />
        </section>
      ) : null}

      <div className="grid today-grid">
        <section className="card" aria-label="Promises">
          <h2>Open promises</h2>
          {commitments.length === 0 ? (
            <p className="muted">None.</p>
          ) : (
            <ul className="agenda">
              {commitments.map((c) => (
                <li key={c.id}>
                  <span className="badge badge-muted">{c.direction === "outgoing" ? "You owe" : "They owe"}</span>{" "}
                  {c.title}
                  {c.due_at ? <span className="muted small"> · due {relativeDay(c.due_at, now, tz)}</span> : null}
                </li>
              ))}
            </ul>
          )}
        </section>
        <section className="card" aria-label="Upcoming meetings">
          <h2>Coming up</h2>
          {upcoming_meetings.length === 0 ? (
            <p className="muted">No meetings planned.</p>
          ) : (
            <Timeline items={upcoming_meetings} tz={tz} />
          )}
        </section>
      </div>

      <section className="card" aria-label="History">
        <h2>History</h2>
        {timeline.length === 0 ? (
          <p className="muted">Nothing recorded yet. Emails with {person.name} are added when Gmail is connected.</p>
        ) : (
          <Timeline items={timeline} tz={tz} />
        )}
      </section>

      <section className="card">
        <h2>Details</h2>
        <EditPersonForm person={person} />
      </section>

      <section className="card danger-zone">
        <form action={archivePerson}>
          <input type="hidden" name="id" value={person.id} />
          <button className="button small">Archive {person.name}</button>
          <span className="muted small"> Hidden from People and catch-up suggestions; history is kept.</span>
        </form>
      </section>
    </>
  );
}

function Timeline({ items, tz }: { items: TimelineItem[]; tz: string }) {
  return (
    <ul className="agenda">
      {items.map((t) => {
        const href = recordHref(t.entity_type, t.entity_id);
        const what = t.title ?? KIND_WORDS[t.kind] ?? t.kind;
        return (
          <li key={`${t.entity_id}-${t.at}`}>
            <span className="muted small">{formatInstant(t.at, tz, { dateStyle: "medium", timeStyle: "short" })}</span>{" "}
            <span className="badge badge-muted">
              {KIND_WORDS[t.kind] ?? t.kind}
              {t.direction === "outbound" ? " sent" : t.direction === "inbound" ? " received" : ""}
            </span>{" "}
            {href ? <Link href={href}>{what}</Link> : what}
            {t.summary ? <div className="task-meta">{t.summary}</div> : null}
          </li>
        );
      })}
    </ul>
  );
}
