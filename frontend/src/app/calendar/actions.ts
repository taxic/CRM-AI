"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { request, type CalendarEvent } from "@/lib/backend";
import { eventPayload, FormError, formFields, safeReturnPath } from "@/lib/forms";

export interface FormState {
  error: string | null;
}

export async function saveEvent(_: FormState, form: FormData): Promise<FormState> {
  const fields = formFields(form);
  let body;
  try {
    body = eventPayload(fields);
  } catch (err) {
    if (err instanceof FormError) return { error: err.message };
    throw err;
  }
  const res = fields.id
    ? await request<CalendarEvent>(`/api/events/${encodeURIComponent(fields.id)}`, {
        method: "PATCH",
        body,
      })
    : await request<CalendarEvent>("/api/events", { method: "POST", body });
  if (!res.ok) return { error: res.error };
  revalidatePath("/", "layout");
  redirect(safeReturnPath(fields.return_to, `/calendar?date=${fields.start_date}`));
}

export async function deleteEvent(form: FormData): Promise<void> {
  const { id, return_to } = formFields(form);
  await request<void>(`/api/events/${encodeURIComponent(id ?? "")}`, { method: "DELETE" });
  revalidatePath("/", "layout");
  redirect(safeReturnPath(return_to, "/calendar"));
}
