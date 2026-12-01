"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { automationPayload, type Automation } from "@/lib/automation";
import { request } from "@/lib/backend";
import { FormError, formFields } from "@/lib/forms";

export interface FormState {
  error: string | null;
  saved: number;
}

export async function saveAutomation(prev: FormState, form: FormData): Promise<FormState> {
  const fields = formFields(form);
  let body;
  try {
    body = automationPayload(fields);
  } catch (err) {
    if (err instanceof FormError) return { ...prev, error: err.message };
    throw err;
  }
  const id = fields.id;
  const res = id
    ? await request<Automation>(`/api/automations/${encodeURIComponent(id)}`, { method: "PATCH", body })
    : await request<Automation>("/api/automations", { method: "POST", body });
  if (!res.ok) return { ...prev, error: res.error };
  revalidatePath("/automations", "layout");
  if (id) redirect(`/automations/${id}?saved=1`);
  return { error: null, saved: prev.saved + 1 };
}

export async function toggleAutomation(form: FormData): Promise<void> {
  const { id, enabled } = formFields(form);
  await request(`/api/automations/${encodeURIComponent(id ?? "")}`, {
    method: "PATCH",
    body: { enabled: enabled === "true" },
  });
  revalidatePath("/automations", "layout");
}

export async function runAutomationNow(form: FormData): Promise<void> {
  const { id, return_to } = formFields(form);
  await request(`/api/automations/${encodeURIComponent(id ?? "")}/run`, { method: "POST" });
  revalidatePath("/automations", "layout");
  redirect(`${return_to === "detail" ? `/automations/${id}` : "/automations"}?queued=1`);
}

export async function deleteAutomation(form: FormData): Promise<void> {
  const { id } = formFields(form);
  await request(`/api/automations/${encodeURIComponent(id ?? "")}`, { method: "DELETE" });
  revalidatePath("/automations", "layout");
  redirect("/automations");
}
