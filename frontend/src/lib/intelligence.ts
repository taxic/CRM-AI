/**
 * Phase 8: the briefing, priorities, people and their relationship health,
 * and follow-up suggestions. Types, backend calls and small pure helpers.
 * Server-side only, like the rest of src/lib.
 */

import { request, type Page, type Task } from "./backend";
import { FormError, type Fields } from "./forms";
import { addDays, dayKey } from "./time";

// --- types -------------------------------------------------------------------

export type HealthStatus = "ok" | "due_soon" | "overdue" | "unknown";

export interface Relationship {
  person_id: string;
  name: string;
  status: HealthStatus;
  last_contact_at: string | null;
  last_contact_title: string | null;
  days_since: number | null;
  contacts_90d: number;
  cadence_days: number | null;
  cadence_source: "set" | "inferred" | null;
  due_in_days: number | null;
  next_meeting_at: string | null;
  owed_by_me: number;
  owed_to_me: number;
  reasons: string[];
}

export interface Person {
  id: string;
  created_at: string;
  updated_at: string;
  origin: string;
  source_id: string | null;
  name: string;
  email: string | null;
  phone: string | null;
  organization: string | null;
  job_title: string | null;
  notes: string | null;
  contact_every_days: number | null;
  status: "active" | "archived";
}

export interface TimelineItem {
  kind: string;
  at: string;
  title: string | null;
  summary: string | null;
  direction: "inbound" | "outbound" | null;
  entity_type: string;
  entity_id: string;
}

export interface Commitment {
  id: string;
  title: string;
  direction: "outgoing" | "incoming";
  person_id: string | null;
  status: string;
  due_at: string | null;
}

export type SuggestionKind =
  | "awaiting_reply"
  | "reply_needed"
  | "meeting_follow_up"
  | "reconnect"
  | "new_person"
  | "commitment";

export interface Suggestion {
  id: string;
  kind: SuggestionKind;
  status: "pending" | "accepted" | "dismissed" | "expired";
  title: string;
  reason: string | null;
  person_id: string | null;
  source_id: string | null;
  proposal: Record<string, Record<string, unknown>>;
  occurred_at: string | null;
  snoozed_until: string | null;
  entity_type: string | null;
  entity_id: string | null;
  created_at: string;
}

export interface PersonInsights {
  relationship: Relationship;
  timeline: TimelineItem[];
  upcoming_meetings: TimelineItem[];
  commitments: Commitment[];
  suggestions: Suggestion[];
}

export interface PriorityItem {
  task: Task;
  score: number;
  reasons: string[];
}

export interface BriefingTask {
  id: string;
  title: string;
  status: string;
  priority: string;
  due_at: string | null;
  score: number;
  reasons: string[];
}

export interface BriefingCommitment {
  id: string;
  title: string;
  person: string | null;
  person_id: string | null;
  due_at: string | null;
  overdue: boolean;
}

export interface BriefingContent {
  date: string;
  timezone: string;
  agenda: {
    event_id: string;
    title: string;
    starts_at: string;
    ends_at: string | null;
    all_day: boolean;
    location: string | null;
    people: string[];
  }[];
  tasks: { open: number; overdue: number; due_today: number; top: BriefingTask[] };
  commitments: { owed_by_me: BriefingCommitment[]; owed_to_me: BriefingCommitment[] };
  people: { person_id: string; name: string; last_contact_at: string | null; reasons: string[] }[];
  follow_ups: { counts: Record<string, number>; items: { id: string; kind: SuggestionKind; title: string }[] };
  approvals: number;
}

export interface Briefing {
  id: string;
  day: string;
  timezone: string;
  content: BriefingContent;
  summary: string | null;
  summary_error: string | null;
  model: string | null;
  generated_at: string;
}

// --- calls -------------------------------------------------------------------

export const getBriefing = (tz: string) => request<Briefing>("/api/briefing", { query: { timezone: tz } });
export const refreshBriefing = (tz: string) =>
  request<Briefing>("/api/briefing", { method: "POST", query: { timezone: tz }, timeoutMs: 180_000 });
export const getPriorities = (tz: string, limit = 20) =>
  request<{ open_tasks: number; items: PriorityItem[] }>("/api/priorities", {
    query: { timezone: tz, limit: String(limit) },
  });
export const getRelationships = (tz: string, status?: HealthStatus) =>
  request<{ items: Relationship[]; counts: Partial<Record<HealthStatus, number>> }>("/api/relationships", {
    query: { timezone: tz, status },
  });
export const getPerson = (id: string) => request<Person>(`/api/people/${encodeURIComponent(id)}`);
export const getInsights = (id: string, tz: string) =>
  request<PersonInsights>(`/api/people/${encodeURIComponent(id)}/insights`, { query: { timezone: tz } });
export const listPeople = (q?: string) =>
  request<Page<Person>>("/api/people", { query: { q, limit: "200", status: "active" } });
export const listSuggestions = (kind?: SuggestionKind) =>
  request<Page<Suggestion>>("/api/suggestions", { query: { kind, limit: "50" } });

// --- labels ------------------------------------------------------------------

export const HEALTH_LABELS: Record<HealthStatus, string> = {
  overdue: "Overdue",
  due_soon: "Due soon",
  ok: "In touch",
  unknown: "No rhythm yet",
};

export const HEALTH_BADGES: Record<HealthStatus, string> = {
  overdue: "badge-bad",
  due_soon: "badge-warn",
  ok: "badge-good",
  unknown: "badge-muted",
};

export const SUGGESTION_LABELS: Record<SuggestionKind, string> = {
  awaiting_reply: "No reply yet",
  reply_needed: "Reply needed",
  meeting_follow_up: "After a meeting",
  reconnect: "Catch up",
  new_person: "New contact",
  commitment: "Promise in email",
};

/** What pressing Accept will create, in words. */
export function acceptLabel(s: Pick<Suggestion, "proposal">): string {
  if ("person" in s.proposal) return "Add person";
  if ("commitment" in s.proposal) return "Track promise";
  return "Make task";
}

// --- helpers -----------------------------------------------------------------

/** "today", "yesterday", "3 days ago", "in 2 days" for a day relative to now, in a zone. */
export function relativeDay(iso: string, now: Date, tz: string): string {
  const today = dayKey(now, tz);
  const day = dayKey(new Date(iso), tz);
  if (day === today) return "today";
  if (day === addDays(today, -1)) return "yesterday";
  if (day === addDays(today, 1)) return "tomorrow";
  const diff = Math.round((Date.parse(`${day}T00:00:00Z`) - Date.parse(`${today}T00:00:00Z`)) / 86_400_000);
  return diff < 0 ? `${-diff} days ago` : `in ${diff} days`;
}

/** The rhythm in words: "every 14 days (you set)" or "about every 10 days (usual)". */
export function cadenceText(r: Pick<Relationship, "cadence_days" | "cadence_source">): string {
  if (!r.cadence_days) return "No rhythm yet";
  return r.cadence_source === "set"
    ? `Every ${r.cadence_days} days (you set this)`
    : `About every ${r.cadence_days} days (your usual rhythm)`;
}

function text(fields: Fields, name: string): string | null {
  const v = fields[name]?.trim();
  return v ? v : null;
}

/** Form fields → body for POST/PATCH /api/people. Empty fields clear the value when editing. */
export function personPayload(fields: Fields, { editing = false } = {}): Record<string, unknown> {
  const name = text(fields, "name");
  if (!name) throw new FormError("Name is required");
  const body: Record<string, unknown> = { name };
  for (const key of ["email", "phone", "organization", "job_title", "notes"]) {
    const v = text(fields, key);
    if (v !== null || editing) body[key] = v;
  }
  const every = text(fields, "contact_every_days");
  if (every !== null) {
    const n = Number(every);
    if (!Number.isInteger(n) || n < 1 || n > 3650) throw new FormError("Keep in touch every 1 to 3650 days");
    body.contact_every_days = n;
  } else if (editing) {
    body.contact_every_days = null;
  }
  return body;
}
