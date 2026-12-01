"use server";

import { revalidatePath } from "next/cache";
import { reminderPayload, type Reminder } from "@/lib/automation";
import { request } from "@/lib/backend";
import { FormError, formFields } from "@/lib/forms";

export interface FormState {
  error: string | null;
  saved: number;
}

export async function addReminder(prev: FormState, form: FormData): Promise<FormState> {
  let body;
  try {
    body = reminderPayload(formFields(form), new Date());
  } catch (err) {
    if (err instanceof FormError) return { ...prev, error: err.message };
    throw err;
  }
  const res = await request<Reminder>("/api/reminders", { method: "POST", body });
  if (!res.ok) return { ...prev, error: res.error };
  revalidatePath("/", "layout");
  return { error: null, saved: prev.saved + 1 };
}

/** Cancel a reminder, or schedule a cancelled one again. */
export async function setReminderStatus(form: FormData): Promise<void> {
  const { id, status } = formFields(form);
  await request(`/api/reminders/${encodeURIComponent(id ?? "")}`, {
    method: "PATCH",
    body: { status: status === "scheduled" ? "scheduled" : "cancelled" },
  });
  revalidatePath("/", "layout");
}

export async function deleteReminder(form: FormData): Promise<void> {
  const { id } = formFields(form);
  await request(`/api/reminders/${encodeURIComponent(id ?? "")}`, { method: "DELETE" });
  revalidatePath("/", "layout");
}
