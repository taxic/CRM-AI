/** Grouping and display of tasks in the viewer's time zone. */

import type { Task } from "./backend";
import { END_OF_DAY } from "./forms";
import { dayKey, formatDay, formatInstant, timeOfDay, type DayKey } from "./time";

export type TaskGroup = "overdue" | "today" | "upcoming" | "someday";

export const GROUP_LABELS: Record<TaskGroup, string> = {
  overdue: "Overdue",
  today: "Today",
  upcoming: "Upcoming",
  someday: "No due date",
};

export function groupTasks(tasks: Task[], now: Date, tz: string): Record<TaskGroup, Task[]> {
  const today: DayKey = dayKey(now, tz);
  const groups: Record<TaskGroup, Task[]> = { overdue: [], today: [], upcoming: [], someday: [] };
  for (const t of tasks) {
    if (!t.due_at) groups.someday.push(t);
    else if (new Date(t.due_at) < now) groups.overdue.push(t);
    else if (dayKey(t.due_at, tz) === today) groups.today.push(t);
    else groups.upcoming.push(t);
  }
  return groups;
}

/** "Tue 1 Dec", plus the time unless the task is due at the end of the day. */
export function formatDue(dueAt: string, tz: string, now: Date): string {
  const key = dayKey(dueAt, tz);
  const sameYear = key.slice(0, 4) === dayKey(now, tz).slice(0, 4);
  const date = formatDay(key, {
    weekday: "short",
    day: "numeric",
    month: "short",
    ...(sameYear ? {} : { year: "numeric" }),
  });
  const time = timeOfDay(dueAt, tz);
  return time === END_OF_DAY ? date : `${date}, ${formatInstant(dueAt, tz, { timeStyle: "short" })}`;
}

/** Due date and time as form values in the viewer's zone. */
export function dueFormValues(dueAt: string | null, tz: string) {
  if (!dueAt) return { due_date: "", due_time: "" };
  const time = timeOfDay(dueAt, tz);
  return { due_date: dayKey(dueAt, tz), due_time: time === END_OF_DAY ? "" : time };
}
