"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { request } from "@/lib/backend";
import { FormError, formFields } from "@/lib/forms";
import { personPayload, type Person } from "@/lib/intelligence";

export interface FormState {
  error: string | null;
  /** Bumped on each success, so the add form can clear itself. */
  saved: number;
}

export async function createPerson(prev: FormState, form: FormData): Promise<FormState> {
  let body;
  try {
    body = personPayload(formFields(form));
  } catch (err) {
    if (err instanceof FormError) return { ...prev, error: err.message };
    throw err;
  }
  const res = await request<Person>("/api/people", { method: "POST", body });
  if (!res.ok) return { ...prev, error: res.error };
  revalidatePath("/people");
  return { error: null, saved: prev.saved + 1 };
}

export async function updatePerson(prev: FormState, form: FormData): Promise<FormState> {
  const fields = formFields(form);
  let body;
  try {
    body = personPayload(fields, { editing: true });
  } catch (err) {
    if (err instanceof FormError) return { ...prev, error: err.message };
    throw err;
  }
  const res = await request<Person>(`/api/people/${encodeURIComponent(fields.id ?? "")}`, {
    method: "PATCH",
    body,
  });
  if (!res.ok) return { ...prev, error: res.error };
  revalidatePath("/people", "layout");
  return { error: null, saved: prev.saved + 1 };
}

/** Archive a person: hidden from People and no longer suggested for catch-ups. */
export async function archivePerson(form: FormData): Promise<void> {
  const { id } = formFields(form);
  if (!id) return;
  await request<Person>(`/api/people/${encodeURIComponent(id)}`, { method: "PATCH", body: { status: "archived" } });
  revalidatePath("/people", "layout");
  redirect("/people");
}
