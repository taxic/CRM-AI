/** Placing event occurrences and due tasks on the days of a calendar view. */

import type { Occurrence, Task } from "./backend";
import { addDays, dayKey, timeOfDay, zonedToUtc, type DayKey } from "./time";

export type DayItem =
  | { kind: "event"; occurrence: Occurrence; label: string; continued: boolean }
  | { kind: "task"; task: Task; label: string };

/** The days an all-day occurrence covers, in its own zone: [first, end). */
function allDaySpan(o: Occurrence): [DayKey, DayKey] {
  const first = dayKey(o.starts_at, o.timezone);
  let end = o.ends_at ? dayKey(o.ends_at, o.timezone) : addDays(first, 1);
  if (end <= first) end = addDays(first, 1);
  return [first, end];
}

/**
 * Items for each day, in display order: all-day events, timed events by
 * start, then tasks due that day. Timed events are placed in the viewer's
 * zone; all-day events keep their own dates wherever they are viewed from.
 */
export function itemsByDay(
  days: DayKey[],
  occurrences: Occurrence[],
  tasks: Task[],
  tz: string,
): Map<DayKey, DayItem[]> {
  const out = new Map<DayKey, DayItem[]>(days.map((d) => [d, []]));
  const bounds = new Map(
    days.map((d) => [d, [zonedToUtc(d, tz).getTime(), zonedToUtc(addDays(d, 1), tz).getTime()]]),
  );

  for (const o of occurrences.filter((o) => o.all_day)) {
    const [first, end] = allDaySpan(o);
    for (const d of days) {
      if (d >= first && d < end) {
        out.get(d)!.push({ kind: "event", occurrence: o, label: "All day", continued: d !== first });
      }
    }
  }
  for (const o of occurrences.filter((o) => !o.all_day)) {
    const start = Date.parse(o.starts_at);
    const end = o.ends_at ? Date.parse(o.ends_at) : start;
    for (const d of days) {
      const [dayStart, dayEnd] = bounds.get(d)!;
      const touches = start < dayEnd && (end > start ? end > dayStart : start >= dayStart);
      if (!touches) continue;
      const startsToday = start >= dayStart;
      out.get(d)!.push({
        kind: "event",
        occurrence: o,
        label: startsToday ? timeOfDay(o.starts_at, tz) : "cont.",
        continued: !startsToday,
      });
    }
  }
  for (const t of tasks) {
    if (!t.due_at) continue;
    const d = dayKey(t.due_at, tz);
    out.get(d)?.push({ kind: "task", task: t, label: "Due" });
  }
  return out;
}

/** The UTC range covering whole days [first, last] in the viewer's zone. */
export function rangeFor(days: DayKey[], tz: string): { start: string; end: string } {
  return {
    start: zonedToUtc(days[0], tz).toISOString(),
    end: zonedToUtc(addDays(days[days.length - 1], 1), tz).toISOString(),
  };
}
