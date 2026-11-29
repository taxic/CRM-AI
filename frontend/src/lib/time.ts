/**
 * Time zone helpers, with no dependencies beyond Intl.
 *
 * The backend stores instants (UTC). People think in wall-clock times in a
 * zone. These helpers convert between the two, and do date arithmetic on
 * plain "YYYY-MM-DD" day keys so a day is never shifted by a UTC offset.
 */

export type DayKey = string; // "YYYY-MM-DD"

const partsFormatters = new Map<string, Intl.DateTimeFormat>();

function partsFormatter(timeZone: string): Intl.DateTimeFormat {
  let f = partsFormatters.get(timeZone);
  if (!f) {
    f = new Intl.DateTimeFormat("en-US", {
      timeZone,
      hourCycle: "h23",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
    partsFormatters.set(timeZone, f);
  }
  return f;
}

export interface WallClock {
  year: number;
  month: number; // 1-12
  day: number;
  hour: number;
  minute: number;
  second: number;
}

/** The wall-clock reading of an instant in a zone. */
export function wallClock(instant: Date, timeZone: string): WallClock {
  const parts = partsFormatter(timeZone).formatToParts(instant);
  const get = (type: Intl.DateTimeFormatPartTypes) =>
    Number(parts.find((p) => p.type === type)?.value ?? 0);
  return {
    year: get("year"),
    month: get("month"),
    day: get("day"),
    hour: get("hour") % 24,
    minute: get("minute"),
    second: get("second"),
  };
}

function offsetMs(instant: Date, timeZone: string): number {
  const w = wallClock(instant, timeZone);
  const asUtc = Date.UTC(w.year, w.month - 1, w.day, w.hour, w.minute, w.second);
  return asUtc - Math.floor(instant.getTime() / 1000) * 1000;
}

/**
 * The instant at which a zone's clock reads `local` ("YYYY-MM-DD" or
 * "YYYY-MM-DDTHH:mm"). Times skipped by a daylight-saving change resolve to
 * just after the gap; repeated times resolve to one of the two readings.
 */
export function zonedToUtc(local: string, timeZone: string): Date {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?$/.exec(local);
  if (!m) throw new Error(`Invalid local date/time: ${local}`);
  const guess = Date.UTC(+m[1], +m[2] - 1, +m[3], +(m[4] ?? 0), +(m[5] ?? 0));
  const first = offsetMs(new Date(guess), timeZone);
  let result = guess - first;
  const second = offsetMs(new Date(result), timeZone);
  if (second !== first) result = guess - second;
  return new Date(result);
}

const pad = (n: number) => String(n).padStart(2, "0");

/** The day an instant falls on in a zone. */
export function dayKey(instant: Date | string, timeZone: string): DayKey {
  const w = wallClock(new Date(instant), timeZone);
  return `${w.year}-${pad(w.month)}-${pad(w.day)}`;
}

/** "HH:mm" of an instant in a zone. */
export function timeOfDay(instant: Date | string, timeZone: string): string {
  const w = wallClock(new Date(instant), timeZone);
  return `${pad(w.hour)}:${pad(w.minute)}`;
}

export function isDayKey(value: string | undefined | null): value is DayKey {
  return !!value && /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(value));
}

function keyToUtcDate(key: DayKey): Date {
  const [y, m, d] = key.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d));
}

function utcDateToKey(d: Date): DayKey {
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
}

export function addDays(key: DayKey, days: number): DayKey {
  const d = keyToUtcDate(key);
  d.setUTCDate(d.getUTCDate() + days);
  return utcDateToKey(d);
}

export function addMonths(key: DayKey, months: number): DayKey {
  const d = keyToUtcDate(key);
  const day = d.getUTCDate();
  d.setUTCDate(1);
  d.setUTCMonth(d.getUTCMonth() + months);
  const last = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0)).getUTCDate();
  d.setUTCDate(Math.min(day, last));
  return utcDateToKey(d);
}

/** 0 = Monday ... 6 = Sunday. */
export function weekdayIndex(key: DayKey): number {
  return (keyToUtcDate(key).getUTCDay() + 6) % 7;
}

export function startOfWeek(key: DayKey): DayKey {
  return addDays(key, -weekdayIndex(key));
}

export function startOfMonth(key: DayKey): DayKey {
  return `${key.slice(0, 7)}-01`;
}

export function daysBetween(start: DayKey, end: DayKey): number {
  return Math.round((keyToUtcDate(end).getTime() - keyToUtcDate(start).getTime()) / 86_400_000);
}

/** Consecutive day keys from `start`, `count` long. */
export function dayRange(start: DayKey, count: number): DayKey[] {
  return Array.from({ length: count }, (_, i) => addDays(start, i));
}

/** The days shown for a view containing `anchor`: a Monday-first week, or six weeks for a month. */
export function viewDays(view: "week" | "month", anchor: DayKey): DayKey[] {
  if (view === "week") return dayRange(startOfWeek(anchor), 7);
  return dayRange(startOfWeek(startOfMonth(anchor)), 42);
}

export function isValidTimeZone(timeZone: string | undefined | null): timeZone is string {
  if (!timeZone) return false;
  try {
    new Intl.DateTimeFormat("en-US", { timeZone });
    return true;
  } catch {
    return false;
  }
}

export function formatDay(key: DayKey, options: Intl.DateTimeFormatOptions): string {
  return new Intl.DateTimeFormat("en-GB", { ...options, timeZone: "UTC" }).format(
    keyToUtcDate(key),
  );
}

export function formatInstant(
  instant: Date | string,
  timeZone: string,
  options: Intl.DateTimeFormatOptions,
): string {
  return new Intl.DateTimeFormat("en-GB", { ...options, timeZone }).format(new Date(instant));
}

/** Every IANA zone the runtime knows, with UTC first. */
export function timeZoneNames(): string[] {
  const names =
    typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
  return ["UTC", ...names.filter((n) => n !== "UTC")];
}
