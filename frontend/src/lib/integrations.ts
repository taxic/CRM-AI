/**
 * Integrations (Phase 7): Google and MCP servers. Types, backend calls and
 * small pure helpers for the forms. Server-side only, like the rest of src/lib.
 */

import { request } from "./backend";
import { FormError, type Fields } from "./forms";
import type { JobRun } from "./automation";

export type IntegrationKind = "google" | "mcp";
export type IntegrationStatus = "pending" | "connected" | "needs_auth" | "error";

export interface CalendarChoice {
  id: string;
  name: string;
  primary: boolean;
  timezone: string;
  selected: boolean;
}

export interface McpTool {
  name: string;
  description: string;
  enabled: boolean;
  permission: "read" | "write";
  read_only_hint: boolean;
  assistant_name: string;
}

export interface Integration {
  id: string;
  kind: IntegrationKind;
  name: string;
  enabled: boolean;
  status: IntegrationStatus;
  account: string | null;
  next_sync_at: string | null;
  last_sync_at: string | null;
  last_error: string | null;
  created_at: string;
  calendar: boolean;
  gmail: boolean;
  calendars: CalendarChoice[];
  imported_events: number | null;
  imported_emails: number | null;
  transport: "http" | "stdio" | null;
  url: string | null;
  command: string | null;
  args: string[];
  header_names: string[];
  env_names: string[];
  tools: McpTool[];
}

export interface IntegrationsInfo {
  secret_key_set: boolean;
  google_configured: boolean;
  google_redirect_uri: string;
  mcp_allow_stdio: boolean;
  sync_minutes: number;
}

export const STATUS_LABELS: Record<IntegrationStatus, string> = {
  pending: "Waiting for sign-in",
  connected: "Connected",
  needs_auth: "Sign in again",
  error: "Problem",
};

export const STATUS_BADGES: Record<IntegrationStatus, string> = {
  pending: "badge-muted",
  connected: "badge-good",
  needs_auth: "badge-warn",
  error: "badge-bad",
};

// --- backend calls ---------------------------------------------------------------

const path = (id: string) => `/api/integrations/${encodeURIComponent(id)}`;

export const integrationsInfo = () => request<IntegrationsInfo>("/api/integrations/info");
export const listIntegrations = () => request<Integration[]>("/api/integrations");
export const getIntegration = (id: string) => request<Integration>(path(id));
export const integrationRuns = (id: string) => request<JobRun[]>(`${path(id)}/runs`);

// --- form helpers (pure) -----------------------------------------------------------

/** "Name: value" lines -> {Name: value}. Blank lines are skipped. */
export function parseHeaders(text: string | undefined): Record<string, string> {
  const out: Record<string, string> = {};
  for (const raw of (text ?? "").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    const at = line.indexOf(":");
    const name = at > 0 ? line.slice(0, at).trim() : "";
    if (!/^[A-Za-z0-9-]+$/.test(name)) throw new FormError(`Header lines look like "Authorization: Bearer …" (got "${line}")`);
    out[name] = line.slice(at + 1).trim();
  }
  return out;
}

/** "NAME=value" lines -> {NAME: value}. */
export function parseEnv(text: string | undefined): Record<string, string> {
  const out: Record<string, string> = {};
  for (const raw of (text ?? "").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    const at = line.indexOf("=");
    const name = at > 0 ? line.slice(0, at).trim() : "";
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(name)) throw new FormError(`Variable lines look like "API_KEY=…" (got "${line}")`);
    out[name] = line.slice(at + 1);
  }
  return out;
}

/** Command-line arguments, one per line (so spaces inside one are kept). */
export function parseArgs(text: string | undefined): string[] {
  return (text ?? "")
    .split(/\r?\n/)
    .map((a) => a.trim())
    .filter(Boolean);
}

export function mcpPayload(fields: Fields) {
  const name = fields.name?.trim();
  if (!name) throw new FormError("Give the server a name");
  const transport = fields.transport === "stdio" ? "stdio" : "http";
  if (transport === "http") {
    const url = fields.url?.trim() ?? "";
    if (!/^https?:\/\//.test(url)) throw new FormError("The URL must start with http:// or https://");
    return { name, transport, url, headers: parseHeaders(fields.headers) };
  }
  const command = fields.command?.trim();
  if (!command) throw new FormError("Enter the command that starts the server");
  return { name, transport, command, args: parseArgs(fields.args), env: parseEnv(fields.env) };
}

/** Tool switches from the tools form: on_<name> checkboxes and perm_<name> selects. */
export function toolChoices(fields: Fields, names: string[]) {
  return names.map((name) => ({
    name,
    enabled: fields[`on_${name}`] === "on",
    permission: fields[`perm_${name}`] === "read" ? ("read" as const) : ("write" as const),
  }));
}

/** Calendar ids ticked in the calendars form (cal_<index> checkboxes). */
export function selectedCalendars(fields: Fields, calendars: CalendarChoice[]): string[] {
  return calendars.filter((_, i) => fields[`cal_${i}`] === "on").map((c) => c.id);
}
