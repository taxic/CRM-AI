/**
 * Typed calls to the backend's task, event, project and calendar endpoints.
 *
 * Used only on the server (server components and server actions), so the
 * backend is never exposed to the browser. Errors are returned, not thrown,
 * so pages can show what went wrong.
 */

import { backendUrl } from "./api";

export type TaskStatus = "todo" | "in_progress" | "waiting" | "done" | "cancelled";
export type Priority = "low" | "normal" | "high" | "urgent";
export type EventStatus = "tentative" | "confirmed" | "cancelled";

export const OPEN_TASK_STATUSES: TaskStatus[] = ["todo", "in_progress", "waiting"];

export const TASK_STATUS_LABELS: Record<TaskStatus, string> = {
  todo: "To do",
  in_progress: "In progress",
  waiting: "Waiting",
  done: "Done",
  cancelled: "Cancelled",
};

export const PRIORITY_LABELS: Record<Priority, string> = {
  low: "Low",
  normal: "Normal",
  high: "High",
  urgent: "Urgent",
};

export const EVENT_STATUS_LABELS: Record<EventStatus, string> = {
  confirmed: "Confirmed",
  tentative: "Tentative",
  cancelled: "Cancelled",
};

interface Record_ {
  id: string;
  created_at: string;
  updated_at: string;
  source_id: string | null;
  origin: string;
}

export interface Task extends Record_ {
  title: string;
  description: string | null;
  status: TaskStatus;
  priority: Priority;
  due_at: string | null;
  completed_at: string | null;
  project_id: string | null;
}

export interface CalendarEvent extends Record_ {
  title: string;
  description: string | null;
  location: string | null;
  starts_at: string;
  ends_at: string | null;
  all_day: boolean;
  timezone: string;
  recurrence_rule: string | null;
  status: EventStatus;
  project_id: string | null;
  attendees: { person_id: string; response: string }[];
}

export interface Project extends Record_ {
  name: string;
  status: string;
}

export interface Occurrence {
  event_id: string;
  title: string;
  location: string | null;
  starts_at: string;
  ends_at: string | null;
  all_day: boolean;
  timezone: string;
  status: EventStatus;
  recurring: boolean;
  project_id: string | null;
}

export interface CalendarRange {
  start: string;
  end: string;
  occurrences: Occurrence[];
  tasks: Task[];
  truncated: boolean;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export type Result<T> = { ok: true; data: T } | { ok: false; status: number; error: string };

interface ErrorBody {
  error?: {
    message?: string;
    details?: { loc?: (string | number)[]; msg?: string }[];
  };
}

/** A readable message from the backend's error envelope. */
export function errorMessage(status: number, body: unknown): string {
  const err = (body as ErrorBody | null)?.error;
  if (err?.details?.length) {
    return err.details
      .map((d) => {
        const field = (d.loc ?? []).filter((p) => p !== "body" && p !== "query").join(".");
        const msg = (d.msg ?? "invalid").replace(/^Value error, /, "");
        return field ? `${field}: ${msg}` : msg;
      })
      .join("; ");
  }
  return err?.message ?? `Backend returned HTTP ${status}`;
}

export async function request<T>(
  path: string,
  init: {
    method?: string;
    body?: unknown;
    query?: Record<string, string | string[] | undefined>;
    /** Defaults to 10 s. Model calls need much longer. */
    timeoutMs?: number;
  } = {},
  fetchImpl: typeof fetch = fetch,
  base: string = backendUrl(),
): Promise<Result<T>> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(init.query ?? {})) {
    for (const v of Array.isArray(value) ? value : value === undefined ? [] : [value]) {
      params.append(key, v);
    }
  }
  const qs = params.size ? `?${params}` : "";
  try {
    const res = await fetchImpl(`${base}${path}${qs}`, {
      method: init.method ?? "GET",
      headers: init.body === undefined ? undefined : { "content-type": "application/json" },
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      cache: "no-store",
      signal: AbortSignal.timeout(init.timeoutMs ?? 10_000),
    });
    if (res.status === 204) return { ok: true, data: undefined as T };
    const body: unknown = await res.json().catch(() => null);
    if (!res.ok) return { ok: false, status: res.status, error: errorMessage(res.status, body) };
    return { ok: true, data: body as T };
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return { ok: false, status: 0, error: `Cannot reach backend: ${message}` };
  }
}

export const listTasks = (query: Record<string, string | string[] | undefined>) =>
  request<Page<Task>>("/api/tasks", { query });
export const getTask = (id: string) => request<Task>(`/api/tasks/${encodeURIComponent(id)}`);
export const getEvent = (id: string) =>
  request<CalendarEvent>(`/api/events/${encodeURIComponent(id)}`);
export const listProjects = () =>
  request<Page<Project>>("/api/projects", { query: { limit: "200" } });
export const getCalendar = (start: string, end: string) =>
  request<CalendarRange>("/api/calendar", { query: { start, end } });
