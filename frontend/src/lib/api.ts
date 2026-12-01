/**
 * Typed client for the backend API.
 *
 * The frontend only ever talks to the backend through its documented HTTP API
 * (OpenAPI at <backend>/docs). No business logic or model calls live here.
 *
 * Requests are made server-side (from Next.js server components), so the
 * backend URL is read at request time and the backend never has to be exposed
 * to the browser.
 */

export type Health = "ok" | "degraded" | "unavailable";

export interface ProviderHealth {
  provider: string;
  base_url: string;
  reachable: boolean;
  version: string | null;
  latency_ms: number | null;
  error: string | null;
}

export interface ModelCapabilities {
  completion: boolean | null;
  tools: boolean | null;
  embedding: boolean | null;
  vision: boolean | null;
  thinking: boolean | null;
  context_length: number | null;
  raw: string[];
}

export interface RoleStatus {
  role: "chat" | "extraction" | "embedding";
  model: string | null;
  status: "ready" | "not_installed" | "not_configured" | "unknown";
  capabilities: ModelCapabilities | null;
  warning: string | null;
}

export interface ModelInfo {
  name: string;
  size_bytes: number | null;
  family: string | null;
  parameter_size: string | null;
  quantization: string | null;
}

export interface SystemStatus {
  status: Health;
  api: { status: "ok"; service: string; version: string; environment: string; time: string };
  database: {
    status: "ok" | "unavailable";
    server_version: string | null;
    migration_revision: string | null;
    latency_ms: number | null;
    error: string | null;
  };
  models: {
    status: Health;
    provider: ProviderHealth;
    cloud_models_enabled: boolean;
    installed_models: ModelInfo[];
    roles: RoleStatus[];
  };
  /** Background worker (reminders, automations); absent on older backends. */
  worker?: {
    status: "ok" | "stale" | "not_running" | "unknown";
    host: string | null;
    last_seen_at: string | null;
    in_api: boolean;
    tick_seconds: number;
    jobs: string[];
    detail: string | null;
  } | null;
}

export type StatusResult =
  | { ok: true; data: SystemStatus }
  | { ok: false; error: string; backendUrl: string };

export function backendUrl(): string {
  return (process.env.BACKEND_URL ?? "http://localhost:8000").replace(/\/+$/, "");
}

export async function fetchSystemStatus(
  fetchImpl: typeof fetch = fetch,
  base: string = backendUrl(),
): Promise<StatusResult> {
  try {
    const res = await fetchImpl(`${base}/api/status`, {
      cache: "no-store",
      signal: AbortSignal.timeout(10_000),
    });
    if (!res.ok) {
      return { ok: false, error: `Backend returned HTTP ${res.status}`, backendUrl: base };
    }
    return { ok: true, data: (await res.json()) as SystemStatus };
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return { ok: false, error: `Cannot reach backend: ${message}`, backendUrl: base };
  }
}

export function roleLabel(status: RoleStatus["status"]): string {
  return {
    ready: "Installed",
    not_installed: "Not installed",
    not_configured: "Not configured",
    unknown: "Unknown (Ollama unreachable)",
  }[status];
}

export function formatBytes(bytes: number | null): string {
  if (bytes == null) return "";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i++;
  }
  return `${value.toFixed(value >= 10 || i === 0 ? 0 : 1)} ${units[i]}`;
}
