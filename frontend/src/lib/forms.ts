/**
 * Turn submitted form fields into API payloads. Pure functions, so the
 * time zone handling can be tested without a browser or a backend.
 */

import { buildRule, type RepeatPreset } from "./recurrence";
import { addDays, dayKey, isDayKey, isValidTimeZone, timeOfDay, zonedToUtc } from "./time";

export type Fields = Record<string, string | undefined>;

/** A task due date with no time is due at the end of that day. */
export const END_OF_DAY = "23:59";

export class FormError extends Error {}

export function formFields(form: FormData): Fields {
  const out: Fields = {};
  for (const [k, v] of form.entries()) if (typeof v === "string") out[k] = v;
  return out;
}

function text(fields: Fields, name: string): string | null {
  const v = fields[name]?.trim();
  return v ? v : null;
}

function zone(fields: Fields, name = "timezone"): string {
  const tz = text(fields, name) ?? "UTC";
  if (!isValidTimeZone(tz)) throw new FormError(`Unknown time zone: ${tz}`);
  return tz;
}

function day(fields: Fields, name: string, label: string): string {
  const v = text(fields, name);
  if (!isDayKey(v)) throw new FormError(`${label} is required`);
  return v;
}

function clock(value: string | null, label: string): string {
  if (!value || !/^\d{2}:\d{2}$/.test(value)) throw new FormError(`${label} is required`);
  return value;
}

export function taskPayload(fields: Fields) {
  const title = text(fields, "title");
  if (!title) throw new FormError("Title is required");
  const tz = zone(fields);
  const dueDate = text(fields, "due_date");
  let due_at: string | null = null;
  if (dueDate) {
    if (!isDayKey(dueDate)) throw new FormError("Due date is not a valid date");
    const time = text(fields, "due_time") ?? END_OF_DAY;
    due_at = zonedToUtc(`${dueDate}T${clock(time, "Due time")}`, tz).toISOString();
  }
  const payload: Record<string, unknown> = {
    title,
    due_at,
    priority: text(fields, "priority") ?? "normal",
    project_id: text(fields, "project_id"),
  };
  // Quick add only sends a title, due date and priority; the edit form sends the rest.
  if ("description" in fields) payload.description = text(fields, "description");
  if ("status" in fields) payload.status = text(fields, "status") ?? "todo";
  return payload;
}

export function eventPayload(fields: Fields) {
  const title = text(fields, "title");
  if (!title) throw new FormError("Title is required");
  const tz = zone(fields);
  const allDay = fields.all_day === "on";
  const startDate = day(fields, "start_date", "Start date");
  const endDate = text(fields, "end_date") ?? startDate;
  if (!isDayKey(endDate)) throw new FormError("End date is not a valid date");

  let starts: Date;
  let ends: Date;
  if (allDay) {
    // Whole days in the event's zone; the end is the following midnight.
    starts = zonedToUtc(startDate, tz);
    ends = zonedToUtc(addDays(endDate, 1), tz);
  } else {
    starts = zonedToUtc(`${startDate}T${clock(text(fields, "start_time"), "Start time")}`, tz);
    ends = zonedToUtc(`${endDate}T${clock(text(fields, "end_time"), "End time")}`, tz);
  }
  if (ends < starts) throw new FormError("The event ends before it starts");

  const until = text(fields, "repeat_until");
  if (until && !isDayKey(until)) throw new FormError("Repeat until is not a valid date");
  if (until && until < startDate) throw new FormError("Repeat until is before the start date");
  const preset = (text(fields, "repeat") ?? "none") as RepeatPreset;

  return {
    title,
    description: text(fields, "description"),
    location: text(fields, "location"),
    starts_at: starts.toISOString(),
    ends_at: ends.toISOString(),
    all_day: allDay,
    timezone: tz,
    recurrence_rule: buildRule(preset, until, text(fields, "existing_rule")),
    status: text(fields, "status") ?? "confirmed",
    project_id: text(fields, "project_id"),
  };
}

/** Initial form values for an existing event, in its own time zone. */
export function eventFormValues(event: {
  starts_at: string;
  ends_at: string | null;
  all_day: boolean;
  timezone: string;
}) {
  const tz = event.timezone;
  const end = event.ends_at ?? event.starts_at;
  return {
    start_date: dayKey(event.starts_at, tz),
    start_time: timeOfDay(event.starts_at, tz),
    // All-day ends are exclusive; the form shows the last day.
    end_date: event.all_day && event.ends_at ? addDays(dayKey(end, tz), -1) : dayKey(end, tz),
    end_time: timeOfDay(end, tz),
  };
}

/** Only redirect to paths inside this app. */
export function safeReturnPath(value: string | undefined, fallback: string): string {
  return value && value.startsWith("/") && !value.startsWith("//") ? value : fallback;
}
