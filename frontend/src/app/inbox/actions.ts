"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { request } from "@/lib/backend";
import { formFields } from "@/lib/forms";

const OPS = new Set(["read", "unread", "dismiss"]);

/** Mark one inbox item read, unread or dismissed. */
export async function markNotification(form: FormData): Promise<void> {
  const { id, op } = formFields(form);
  if (!id || !op || !OPS.has(op)) return;
  await request(`/api/notifications/${encodeURIComponent(id)}/${op}`, { method: "POST" });
  revalidatePath("/", "layout");
}

export async function snoozeNotification(form: FormData): Promise<void> {
  const { id, until } = formFields(form);
  if (!id || !until) return;
  await request(`/api/notifications/${encodeURIComponent(id)}/snooze`, { method: "POST", body: { until } });
  revalidatePath("/", "layout");
}

export async function markAllRead(): Promise<void> {
  await request("/api/notifications/read-all", { method: "POST" });
  revalidatePath("/", "layout");
}

/** Approve (carry out) or reject an action the assistant proposed. */
export async function decideApproval(form: FormData): Promise<void> {
  const { id, decision } = formFields(form);
  if (!id || (decision !== "approve" && decision !== "reject")) return;
  // Approving runs the change; allow for a slow search index on memories.
  const res = await request(`/api/approvals/${encodeURIComponent(id)}/${decision}`, {
    method: "POST",
    timeoutMs: 60_000,
  });
  revalidatePath("/", "layout");
  if (!res.ok) redirect(`/inbox?error=${encodeURIComponent(res.error)}`);
}
