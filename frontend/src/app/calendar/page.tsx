import Link from "next/link";
import { getCalendar } from "@/lib/backend";
import { itemsByDay, rangeFor, type DayItem } from "@/lib/calendar";
import {
  addDays,
  addMonths,
  dayKey,
  formatDay,
  formatInstant,
  isDayKey,
  viewDays,
  type DayKey,
} from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";

export const dynamic = "force-dynamic";

type View = "week" | "month";
const MONTH_CELL_LIMIT = 4;
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export default async function CalendarPage({
  searchParams,
}: {
  searchParams: Promise<{ view?: string; date?: string }>;
}) {
  const params = await searchParams;
  const view: View = params.view === "month" ? "month" : "week";
  const tz = await viewerTimeZone();
  const today = dayKey(new Date(), tz);
  const anchor = isDayKey(params.date) ? params.date : today;
  const days = viewDays(view, anchor);
  const { start, end } = rangeFor(days, tz);
  const res = await getCalendar(start, end);

  const href = (v: View, d: DayKey) => `/calendar?view=${v}&date=${d}`;
  const prev = view === "week" ? addDays(anchor, -7) : addMonths(anchor, -1);
  const next = view === "week" ? addDays(anchor, 7) : addMonths(anchor, 1);
  const here = href(view, anchor);
  const title =
    view === "month"
      ? formatDay(anchor, { month: "long", year: "numeric" })
      : `${formatDay(days[0], { day: "numeric", month: "short" })} – ${formatDay(days[6], {
          day: "numeric",
          month: "short",
          year: "numeric",
        })}`;

  const items = res.ok ? itemsByDay(days, res.data.occurrences, res.data.tasks, tz) : null;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Calendar</h1>
          <p className="muted">
            Events take up time; tasks due are shown alongside. Times in {tz.replaceAll("_", " ")}.
          </p>
        </div>
        <div className="page-actions">
          <Link
            className="button primary"
            href={`/calendar/events/new?date=${anchor}&return_to=${encodeURIComponent(here)}`}
          >
            New event
          </Link>
        </div>
      </div>

      <div className="cal-toolbar">
        <div className="cal-nav">
          <Link className="button" href={href(view, prev)} aria-label="Previous">
            ‹
          </Link>
          <Link className="button" href={href(view, today)}>
            Today
          </Link>
          <Link className="button" href={href(view, next)} aria-label="Next">
            ›
          </Link>
          <h2 className="cal-title">{title}</h2>
        </div>
        <div className="tabs">
          <Link href={href("week", anchor)} className={view === "week" ? "tab active" : "tab"}>
            Week
          </Link>
          <Link href={href("month", anchor)} className={view === "month" ? "tab active" : "tab"}>
            Month
          </Link>
        </div>
      </div>

      {!res.ok || !items ? (
        <section className="card">
          <p className="error">{res.ok ? "" : res.error}</p>
        </section>
      ) : (
        <>
          <div className={`cal-grid cal-${view}`} data-testid="calendar-grid">
            {WEEKDAYS.map((d) => (
              <div key={d} className="cal-weekday">
                {d}
              </div>
            ))}
            {days.map((d) => (
              <DayCell
                key={d}
                day={d}
                items={items.get(d) ?? []}
                isToday={d === today}
                outside={view === "month" && d.slice(0, 7) !== anchor.slice(0, 7)}
                limit={view === "month" ? MONTH_CELL_LIMIT : undefined}
                showWeekday={view === "week"}
                tz={tz}
                returnTo={here}
              />
            ))}
          </div>
          {res.data.truncated ? (
            <p className="muted small">
              This range has more items than can be shown; switch to the week view to see them all.
            </p>
          ) : null}
        </>
      )}
    </>
  );
}

function DayCell({
  day,
  items,
  isToday,
  outside,
  limit,
  showWeekday,
  tz,
  returnTo,
}: {
  day: DayKey;
  showWeekday: boolean;
  items: DayItem[];
  isToday: boolean;
  outside: boolean;
  limit?: number;
  tz: string;
  returnTo: string;
}) {
  const shown = limit ? items.slice(0, limit) : items;
  const hidden = items.length - shown.length;
  const back = encodeURIComponent(returnTo);
  return (
    <div
      className={`cal-day${isToday ? " today" : ""}${outside ? " outside" : ""}`}
      data-day={day}
    >
      <div className="cal-day-head">
        <Link
          href={`/calendar/events/new?date=${day}&return_to=${back}`}
          className="cal-date"
          title="Add an event on this day"
        >
          {formatDay(day, {
            day: "numeric",
            ...(showWeekday ? { weekday: "short" } : {}),
            ...(day.endsWith("-01") ? { month: "short" } : {}),
          })}
        </Link>
      </div>
      <ul className="cal-items">
        {shown.map((item) =>
          item.kind === "event" ? (
            <li key={`e-${item.occurrence.event_id}-${item.occurrence.starts_at}`}>
              <Link
                href={`/calendar/events/${item.occurrence.event_id}?return_to=${back}`}
                className={`chip chip-event${item.occurrence.all_day ? " chip-allday" : ""}${
                  item.occurrence.status !== "confirmed" ? ` chip-${item.occurrence.status}` : ""
                }`}
                title={eventTooltip(item, tz)}
              >
                <span className="chip-time">{item.label}</span>
                <span className="chip-title">
                  {item.occurrence.title}
                  {item.occurrence.recurring ? " ↻" : ""}
                </span>
              </Link>
            </li>
          ) : (
            <li key={`t-${item.task.id}`}>
              <Link
                href={`/tasks/${item.task.id}?return_to=${back}`}
                className={`chip chip-task${item.task.status === "done" ? " chip-done" : ""}`}
                title={`Task due ${formatInstant(item.task.due_at!, tz, { dateStyle: "medium", timeStyle: "short" })}`}
              >
                <span className="chip-time">{item.task.status === "done" ? "✓" : "☐"}</span>
                <span className="chip-title">{item.task.title}</span>
              </Link>
            </li>
          ),
        )}
        {hidden > 0 ? (
          <li>
            <Link href={`/calendar?view=week&date=${day}`} className="muted small">
              +{hidden} more
            </Link>
          </li>
        ) : null}
      </ul>
    </div>
  );
}

function eventTooltip(item: Extract<DayItem, { kind: "event" }>, tz: string): string {
  const o = item.occurrence;
  const parts = [o.title];
  if (!o.all_day) {
    const fmt = (z: string) =>
      `${formatInstant(o.starts_at, z, { timeStyle: "short" })}${
        o.ends_at ? `–${formatInstant(o.ends_at, z, { timeStyle: "short" })}` : ""
      }`;
    parts.push(fmt(tz));
    if (o.timezone !== tz) parts.push(`(${fmt(o.timezone)} ${o.timezone})`);
  }
  if (o.location) parts.push(`@ ${o.location}`);
  if (o.recurring) parts.push("repeats");
  if (o.status !== "confirmed") parts.push(o.status);
  return parts.join(" · ");
}
