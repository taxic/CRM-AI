import Link from "next/link";
import { HealthCard } from "@/components/HealthCard";
import { SuggestionList } from "@/components/Suggestions";
import { listAutomations } from "@/lib/automation";
import { getOverview, getUnits } from "@/lib/fitness";
import { getBriefing, listSuggestions, relativeDay, type Briefing, type BriefingCommitment } from "@/lib/intelligence";
import { dayKey, formatInstant } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";
import { checkFollowUps, rebuildBriefing, scheduleBriefing } from "./actions";

export const dynamic = "force-dynamic";

export default async function TodayPage({ searchParams }: { searchParams: Promise<{ error?: string }> }) {
  const params = await searchParams;
  const tz = await viewerTimeZone();
  const now = new Date();
  const today = dayKey(now, tz);
  const [briefingRes, suggestionsRes, automationsRes, overviewRes, units] = await Promise.all([
    getBriefing(tz),
    listSuggestions(),
    listAutomations(),
    getOverview(today),
    getUnits(),
  ]);
  const scheduled =
    automationsRes.ok && automationsRes.data.items.some((a) => a.action === "briefing" && a.enabled);

  if (!briefingRes.ok) {
    return (
      <>
        <h1>Today</h1>
        <p className="error card">{briefingRes.error}</p>
      </>
    );
  }
  const b = briefingRes.data;
  const c = b.content;
  const day = formatInstant(`${c.date}T12:00:00Z`, "UTC", { weekday: "long", day: "numeric", month: "long" });

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Today</h1>
          <p className="muted">
            {day} · updated {formatInstant(b.generated_at, tz, { timeStyle: "short" })}
          </p>
        </div>
        <div className="page-actions">
          <form action={rebuildBriefing}>
            <button className="button small">{b.summary ? "Refresh" : "Refresh with summary"}</button>
          </form>
        </div>
      </div>
      {params.error ? <p className="error card">{params.error}</p> : null}

      <Summary briefing={b} />

      <div className="grid today-grid">
        <section className="card" aria-label="Meetings today">
          <h2>Meetings</h2>
          {c.agenda.length === 0 ? (
            <p className="muted">Nothing on the calendar today.</p>
          ) : (
            <ul className="agenda">
              {c.agenda.map((e) => (
                <li key={`${e.event_id}-${e.starts_at}`}>
                  <span className="chip-time">
                    {e.all_day
                      ? "All day"
                      : `${formatInstant(e.starts_at, tz, { timeStyle: "short" })}${e.ends_at ? `–${formatInstant(e.ends_at, tz, { timeStyle: "short" })}` : ""}`}
                  </span>{" "}
                  <Link href={`/calendar/events/${e.event_id}`}>{e.title}</Link>
                  {e.people.length ? <span className="muted small"> with {e.people.join(", ")}</span> : null}
                  {e.location ? <span className="muted small"> · {e.location}</span> : null}
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="card" aria-label="Do first">
          <h2>Do first</h2>
          <p className="muted small">
            {c.tasks.open} open · {c.tasks.overdue} overdue · {c.tasks.due_today} more due today
          </p>
          {c.tasks.top.length === 0 ? (
            <p className="muted">No open tasks.</p>
          ) : (
            <ol className="focus-list">
              {c.tasks.top.map((t) => (
                <li key={t.id} data-testid="focus">
                  <Link href={`/tasks/${t.id}`}>{t.title}</Link>
                  {t.reasons.length ? <div className="task-meta">{t.reasons.join(" · ")}</div> : null}
                </li>
              ))}
            </ol>
          )}
          <p className="small">
            <Link href="/tasks">All tasks</Link>
          </p>
        </section>
      </div>

      {c.commitments.owed_by_me.length || c.commitments.owed_to_me.length ? (
        <div className="grid today-grid">
          <Promises title="You promised" items={c.commitments.owed_by_me} tz={tz} now={now} />
          <Promises title="Waiting on others" items={c.commitments.owed_to_me} tz={tz} now={now} />
        </div>
      ) : null}

      {c.people.length ? (
        <section className="card" aria-label="People to get back to">
          <h2>Get back in touch</h2>
          <ul className="inbox-list">
            {c.people.map((p) => (
              <li key={p.person_id} className="inbox-row">
                <span className="badge badge-bad">Overdue</span>
                <div className="inbox-main">
                  <Link href={`/people/${p.person_id}`} className="inbox-title">
                    {p.name}
                  </Link>
                  <div className="task-meta">{p.reasons.join(" · ")}</div>
                </div>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <HealthCard overview={overviewRes} units={units} today={today} />

      <section className="card" aria-label="Suggested follow-ups">
        <div className="card-head">
          <h2>Suggested follow-ups</h2>
          <form action={checkFollowUps}>
            <input type="hidden" name="return_to" value="/today" />
            <button className="button small">Check now</button>
          </form>
        </div>
        {!suggestionsRes.ok ? (
          <p className="error">{suggestionsRes.error}</p>
        ) : suggestionsRes.data.items.length === 0 ? (
          <p className="muted">
            Nothing to follow up. Unanswered emails, meetings that just ended, people you have not talked to in a while
            and promises found in email show up here.
          </p>
        ) : (
          <SuggestionList items={suggestionsRes.data.items} tz={tz} now={now} returnTo="/today" />
        )}
      </section>

      {c.approvals ? (
        <p className="card">
          {c.approvals} change{c.approvals === 1 ? "" : "s"} waiting for your approval in the{" "}
          <Link href="/inbox">Inbox</Link>.
        </p>
      ) : null}

      {!scheduled ? (
        <section className="card" aria-label="Morning briefing">
          <form action={scheduleBriefing} className="quick-add">
            <span>Send me this briefing on weekday mornings at</span>
            <input type="time" name="time" defaultValue="07:30" aria-label="Time" />
            <button className="button small primary">Schedule it</button>
          </form>
          <p className="muted small">It lands in your Inbox. You can change it under Automations.</p>
        </section>
      ) : null}
    </>
  );
}

function Summary({ briefing }: { briefing: Briefing }) {
  if (briefing.summary) {
    return (
      <section className="card briefing-summary" aria-label="Summary">
        <p>{briefing.summary}</p>
        <p className="muted small">Written by {briefing.model} from the sections below.</p>
      </section>
    );
  }
  if (briefing.summary_error) {
    return <p className="muted small card">{briefing.summary_error}</p>;
  }
  return null;
}

function Promises({
  title,
  items,
  tz,
  now,
}: {
  title: string;
  items: BriefingCommitment[];
  tz: string;
  now: Date;
}) {
  return (
    <section className="card" aria-label={title}>
      <h2>{title}</h2>
      {items.length === 0 ? (
        <p className="muted">Nothing due this week.</p>
      ) : (
        <ul className="agenda">
          {items.map((x) => (
            <li key={x.id}>
              {x.title}
              {x.person ? (
                <span className="muted small">
                  {" "}
                  · {x.person_id ? <Link href={`/people/${x.person_id}`}>{x.person}</Link> : x.person}
                </span>
              ) : null}
              {x.due_at ? (
                <span className={`small ${x.overdue ? "error" : "muted"}`}>
                  {" "}
                  · {x.overdue ? "overdue, was due" : "due"} {relativeDay(x.due_at, now, tz)}
                </span>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
