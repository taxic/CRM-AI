"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { request } from "@/lib/backend";
import { FormError, formFields, safeReturnPath } from "@/lib/forms";
import { memoryPayload, reindex, type Memory } from "@/lib/memory";

export interface FormState {
  error: string | null;
  /** Bumped on each success, so the add form can clear itself. */
  saved: number;
}

export async function createMemory(prev: FormState, form: FormData): Promise<FormState> {
  let body;
  try {
    body = memoryPayload(formFields(form));
  } catch (err) {
    if (err instanceof FormError) return { ...prev, error: err.message };
    throw err;
  }
  const res = await request<Memory>("/api/memories", { method: "POST", body });
  if (!res.ok) return { ...prev, error: res.error };
  revalidatePath("/memory");
  return { error: null, saved: prev.saved + 1 };
}

export async function updateMemory(prev: FormState, form: FormData): Promise<FormState> {
  const fields = formFields(form);
  let body;
  try {
    body = memoryPayload(fields);
  } catch (err) {
    if (err instanceof FormError) return { ...prev, error: err.message };
    throw err;
  }
  const res = await request<Memory>(`/api/memories/${encodeURIComponent(fields.id ?? "")}`, {
    method: "PATCH",
    body,
  });
  if (!res.ok) return { ...prev, error: res.error };
  revalidatePath("/memory", "layout");
  redirect(safeReturnPath(fields.return_to, "/memory"));
}

/** Forget (archive) or restore a memory from the list. */
export async function setMemoryStatus(form: FormData): Promise<void> {
  const { id, status } = formFields(form);
  await request<Memory>(`/api/memories/${encodeURIComponent(id ?? "")}`, {
    method: "PATCH",
    body: { status: status === "archived" ? "archived" : "active" },
  });
  revalidatePath("/memory", "layout");
}

export async function deleteMemory(form: FormData): Promise<void> {
  const { id, return_to } = formFields(form);
  await request<void>(`/api/memories/${encodeURIComponent(id ?? "")}`, { method: "DELETE" });
  revalidatePath("/memory", "layout");
  redirect(safeReturnPath(return_to, "/memory"));
}

export async function runReindex(): Promise<void> {
  const res = await reindex();
  revalidatePath("/memory");
  redirect(res.ok ? "/memory?reindexed=1" : `/memory?reindex_error=${encodeURIComponent(res.error)}`);
}
