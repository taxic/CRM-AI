/**
 * Reminders, the inbox, automations, approvals and the worker: types, backend
 * calls and small pure helpers. Server-side only, like the rest of src/lib.
 */

import { request, type Page } from "./backend";
import { FormError, type Fields } from "./forms";
import { recordHref } from "./memory";
import { addDays, dayKey, isDayKey, isValidTimeZone, zonedToUtc } from "./time";

// --- types -------------------------------------------------------------------

export type ReminderStatus = "scheduled" | "sent" | "cancelled";

export interface Reminder {
  id: string;
  title: string;
  note: string | null;
  remind_at: string;
  entity_type: string | null;
  entity_id: string | null;
  source: "auto" | "custom";
  occurrence_at: string | null;
  status: ReminderStatus;
  sent_at: string | null;
  origin: string;
}

export type NotificationKind = "reminder" | "automation" | "approval" | "system" | "briefing" | "assistant";
export type InboxView = "active" | "snoozed" | "dismissed";

export interface Notification {
  id: string;
  created_at: string;
  kind: NotificationKind;
  title: string;
  body: string | null;
  status: "unread" | "read" | "dismissed";
  read_at: string | null;
  snoozed_until: string | null;
  entity_type: string | null;
  entity_id: string | null;
  reminder_id: string | null;
  automation_id: string | null;
  approval_id: string | null;
  conversation_id: string | null;
}

export interface Approval {
  id: string;
  created_at: string;
  tool: string;
  arguments: Record<string, unknown>;
  summary: string;
  status: "pending" | "approved" | "rejected" | "failed";
  automation_id: string | null;
  conversation_id: string | null;
  decided_at: string | null;
  result_summary: string | null;
  error: string | null;
  entity_type: string | null;
  entity_id: string | null;
}

export type ScheduleKind = "daily" | "interval";
export type AutomationAction = "notify" | "assistant" | "briefing";
export type JobStatus = "succeeded" | "failed" | "retrying";

export interface Automation {
  id: string;
  name: string;
  enabled: boolean;
  schedule: ScheduleKind;
  time_of_day: string | null;
  weekdays: number[];
  interval_minutes: number | null;
  timezone: string;
  action: AutomationAction;
  message: string;
  next_run_at: string | null;
  last_run_at: string | null;
  last_status: JobStatus | null;
  last_error: string | null;
  retry_count: number;
  schedule_text: string;
}

export interface JobRun {
  id: string;
  job: string;
  automation_id: string | null;
  started_at: string;
  finished_at: string | null;
  status: JobStatus;
  attempt: number;
  summary: string | null;
  error: string | null;
}

export interface WorkerStatus {
  status: "ok" | "stale" | "not_running" | "unknown";
  host: string | null;
  version: string | null;
  started_at: string | null;
  last_seen_at: string | null;
  in_api: boolean;
  tick_seconds: number;
  jobs: string[];
  detail: string | null;
}

export interface InboxCount {
  unread: number;
  pending_approvals: number;
}

// --- calls --------------------------------------------------------------------

export const listNotifications = (view: InboxView) =>
  request<Page<Notification>>("/api/notifications", { query: { view, limit: "100" } });
export const inboxCount = () => request<InboxCount>("/api/notifications/count", { timeoutMs: 3_000 });
export const listApprovals = (status = "pending") =>
  request<Page<Approval>>("/api/approvals", { query: { status, limit: "100" } });
export const listAutomations = () =>
  request<Page<Automation>>("/api/automations", { query: { limit: "200" } });
export const getAutomation = (id: string) =>
  request<Automation>(`/api/automations/${encodeURIComponent(id)}`);
export const automationRuns = (id: string) =>
  request<Page<JobRun>>(`/api/automations/${encodeURIComponent(id)}/runs`, { query: { limit: "20" } });
export const getWorker = () => request<WorkerStatus>("/api/worker");
export const workerRuns = () => request<Page<JobRun>>("/api/worker/runs", { query: { limit: "15" } });
export const remindersFor = (entityId: string) =>
  request<Page<Reminder>>("/api/reminders", { query: { entity_id: entityId, limit: "50" } });

// --- labels -------------------------------------------------------------------

export const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export const KIND_LABELS: Record<NotificationKind, string> = {
  reminder: "Reminder",
  automation: "Automation",
  approval: "Approval",
  system: "System",
  briefing: "Briefing",
  assistant: "Assistant",
};

export const JOB_STATUS_LABELS: Record<JobStatus, string> = {
  succeeded: "Succeeded",
  failed: "Failed",
  retrying: "Retrying",
};

export const ACTION_LABELS: Record<AutomationAction, string> = {
  notify: "Post a message",
  assistant: "Ask the assistant",
  briefing: "Daily briefing",
};

// --- helpers ------------------------------------------------------------------

/** Where an inbox item leads: its record, the assistant run, or the automation. */
export function notificationHref(n: Notification): string | null {
  if (n.kind === "briefing") return "/today";
  return (
    recordHref(n.entity_type, n.entity_id) ??
    (n.conversation_id ? `/assistant?c=${n.conversation_id}` : null) ??
    (n.automation_id ? `/automations/${n.automation_id}` : null)
  );
}

/** Snooze choices relative to now, in the viewer's zone. */
export function snoozeOptions(now: Date, tz: string): { label: string; until: string }[] {
  const tomorrow = addDays(dayKey(now, tz), 1);
  return [
    { label: "1 hour", until: new Date(now.getTime() + 3_600_000).toISOString() },
    { label: "3 hours", until: new Date(now.getTime() + 3 * 3_600_000).toISOString() },
    { label: "Tomorrow 08:00", until: zonedToUtc(`${tomorrow}T08:00`, tz).toISOString() },
  ];
}

function text(fields: Fields, name: string): string | null {
  const v = fields[name]?.trim();
  return v ? v : null;
}

/** Form fields -> automation create/update body. */
export function automationPayload(fields: Fields) {
  const name = text(fields, "name");
  if (!name) throw new FormError("Name is required");
  const raw = text(fields, "action");
  const action: AutomationAction = raw === "assistant" || raw === "briefing" ? raw : "notify";
  const message = action === "briefing" ? (text(fields, "message") ?? "Daily briefing") : text(fields, "message");
  if (!message) throw new FormError("Message is required");
  const schedule = text(fields, "schedule") === "interval" ? "interval" : "daily";
  const timezone = text(fields, "timezone") ?? "UTC";
  if (!isValidTimeZone(timezone)) throw new FormError(`Unknown time zone: ${timezone}`);
  const body: Record<string, unknown> = {
    name,
    message,
    action,
    schedule,
    timezone,
    enabled: fields.enabled === "on",
  };
  if (schedule === "daily") {
    const time = text(fields, "time_of_day");
    if (!time || !/^\d{1,2}:\d{2}$/.test(time)) throw new FormError("Time is required");
    const weekdays = WEEKDAYS.map((_, i) => i).filter((i) => fields[`wd${i}`] === "on");
    if (weekdays.length === 0) throw new FormError("Pick at least one day");
    body.time_of_day = time;
    body.weekdays = weekdays;
    body.interval_minutes = null;
  } else {
    const minutes = Number(text(fields, "interval_minutes"));
    if (!Number.isInteger(minutes) || minutes < 5) {
      throw new FormError("Repeat every at least 5 minutes");
    }
    body.interval_minutes = minutes;
    body.time_of_day = null;
  }
  return body;
}

/** Form fields -> custom reminder body (date and time in the viewer's zone). */
export function reminderPayload(fields: Fields, now: Date) {
  const tz = text(fields, "timezone") ?? "UTC";
  if (!isValidTimeZone(tz)) throw new FormError(`Unknown time zone: ${tz}`);
  const date = text(fields, "date");
  if (!isDayKey(date)) throw new FormError("Date is required");
  const time = text(fields, "time");
  if (!time || !/^\d{2}:\d{2}$/.test(time)) throw new FormError("Time is required");
  const at = zonedToUtc(`${date}T${time}`, tz);
  if (at <= now) throw new FormError("Pick a time in the future");
  const body: Record<string, unknown> = { remind_at: at.toISOString(), note: text(fields, "note") };
  const entityType = text(fields, "entity_type");
  const entityId = text(fields, "entity_id");
  if (entityType && entityId) {
    body.entity_type = entityType;
    body.entity_id = entityId;
  }
  const title = text(fields, "title");
  if (title) body.title = title;
  else if (!entityId) throw new FormError("Say what to be reminded about");
  return body;
}
