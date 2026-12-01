"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { request } from "@/lib/backend";
import { FormError, formFields } from "@/lib/forms";
import {
  getIntegration,
  mcpPayload,
  parseEnv,
  parseHeaders,
  selectedCalendars,
  toolChoices,
  type Integration,
} from "@/lib/integrations";

const enc = encodeURIComponent;

function back(id: string | undefined, query: string): never {
  revalidatePath("/integrations", "layout");
  redirect(`${id ? `/integrations/${enc(id)}` : "/integrations"}?${query}`);
}

function fail(id: string | undefined, message: string): never {
  back(id, `error=${enc(message)}`);
}

/** Start Google sign-in: the browser goes to Google, then to the callback route. */
export async function connectGoogle(form: FormData): Promise<void> {
  const f = formFields(form);
  const res = await request<{ integration_id: string; auth_url: string }>("/api/integrations/google/connect", {
    method: "POST",
    body: {
      calendar: f.calendar === "on",
      gmail: f.gmail === "on",
      integration_id: f.id || undefined,
    },
  });
  if (!res.ok) fail(f.id, res.error);
  redirect(res.data.auth_url);
}

/** Finish sign-in with the address the user pasted (when the redirect could not load). */
export async function pasteGoogleAddress(form: FormData): Promise<void> {
  const { url } = formFields(form);
  const res = await request<Integration>("/api/integrations/google/callback", {
    method: "POST",
    body: { url: url ?? "" },
    timeoutMs: 60_000,
  });
  if (!res.ok) fail(undefined, res.error);
  back(res.data.id, "connected=1");
}

export async function addMcpServer(form: FormData): Promise<void> {
  let body;
  try {
    body = mcpPayload(formFields(form));
  } catch (err) {
    if (err instanceof FormError) fail(undefined, err.message);
    throw err;
  }
  const res = await request<Integration>("/api/integrations/mcp", { method: "POST", body, timeoutMs: 90_000 });
  if (!res.ok) fail(undefined, res.error);
  back(res.data.id, "added=1");
}

async function patch(id: string, body: unknown, timeoutMs = 60_000) {
  return request<Integration>(`/api/integrations/${enc(id)}`, { method: "PATCH", body, timeoutMs });
}

export async function toggleIntegration(form: FormData): Promise<void> {
  const { id, enabled, return_to } = formFields(form);
  const res = await patch(id ?? "", { enabled: enabled === "true" });
  if (!res.ok) fail(return_to === "detail" ? id : undefined, res.error);
  back(return_to === "detail" ? id : undefined, "saved=1");
}

export async function saveGoogle(form: FormData): Promise<void> {
  const f = formFields(form);
  const id = f.id ?? "";
  const current = await getIntegration(id);
  if (!current.ok) fail(id, current.error);
  const body: Record<string, unknown> = { gmail: f.gmail === "on", calendar: f.calendar === "on" };
  if (f.calendar === "on" && current.data.calendars.length) {
    body.calendars = selectedCalendars(f, current.data.calendars);
  }
  const res = await patch(id, body);
  if (!res.ok) fail(id, res.error);
  back(id, "saved=1");
}

export async function saveMcp(form: FormData): Promise<void> {
  const f = formFields(form);
  const id = f.id ?? "";
  const current = await getIntegration(id);
  if (!current.ok) fail(id, current.error);
  const body: Record<string, unknown> = {
    tools: toolChoices(
      f,
      current.data.tools.map((t) => t.name),
    ),
  };
  const res = await patch(id, body);
  if (!res.ok) fail(id, res.error);
  back(id, "saved=1");
}

export async function saveMcpConnection(form: FormData): Promise<void> {
  const f = formFields(form);
  const id = f.id ?? "";
  const body: Record<string, unknown> = {};
  try {
    if (f.url !== undefined) body.url = f.url.trim();
    if (f.command !== undefined) body.command = f.command.trim();
    if (f.args !== undefined) body.args = f.args.split(/\r?\n/).map((a) => a.trim()).filter(Boolean);
    // Blank means "keep what is stored": stored values are never shown.
    if (f.headers?.trim()) body.headers = parseHeaders(f.headers);
    if (f.clear_headers === "on") body.headers = {};
    if (f.env?.trim()) body.env = parseEnv(f.env);
  } catch (err) {
    if (err instanceof FormError) fail(id, err.message);
    throw err;
  }
  const res = await patch(id, body, 90_000);
  if (!res.ok) fail(id, res.error);
  back(id, "saved=1");
}

export async function refreshTools(form: FormData): Promise<void> {
  const { id } = formFields(form);
  const res = await request(`/api/integrations/${enc(id ?? "")}/tools/refresh`, {
    method: "POST",
    timeoutMs: 90_000,
  });
  if (!res.ok) fail(id, res.error);
  back(id, "refreshed=1");
}

export async function syncNow(form: FormData): Promise<void> {
  const { id, return_to } = formFields(form);
  const res = await request(`/api/integrations/${enc(id ?? "")}/sync`, { method: "POST" });
  const target = return_to === "detail" ? id : undefined;
  if (!res.ok) fail(target, res.error);
  back(target, "queued=1");
}

export async function removeIntegration(form: FormData): Promise<void> {
  const { id, delete_imported } = formFields(form);
  const res = await request(`/api/integrations/${enc(id ?? "")}`, {
    method: "DELETE",
    query: delete_imported === "on" ? { delete_imported: "true" } : undefined,
    timeoutMs: 60_000,
  });
  if (!res.ok) fail(id, res.error);
  back(undefined, "removed=1");
}
