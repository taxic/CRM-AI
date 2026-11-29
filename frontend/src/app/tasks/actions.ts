"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { request, type Task, type TaskStatus } from "@/lib/backend";
import { FormError, formFields, safeReturnPath, taskPayload } from "@/lib/forms";

export interface FormState {
  error: string | null;
}

function failure(err: unknown): FormState {
  if (err instanceof FormError) return { error: err.message };
  throw err;
}

export async function createTask(_: FormState, form: FormData): Promise<FormState> {
  let body;
  try {
    body = taskPayload(formFields(form));
  } catch (err) {
    return failure(err);
  }
  const res = await request<Task>("/api/tasks", { method: "POST", body });
  if (!res.ok) return { error: res.error };
  revalidatePath("/", "layout");
  return { error: null };
}

export async function updateTask(_: FormState, form: FormData): Promise<FormState> {
  const fields = formFields(form);
  let body;
  try {
    body = taskPayload(fields);
  } catch (err) {
    return failure(err);
  }
  const res = await request<Task>(`/api/tasks/${encodeURIComponent(fields.id ?? "")}`, {
    method: "PATCH",
    body,
  });
  if (!res.ok) return { error: res.error };
  revalidatePath("/", "layout");
  redirect(safeReturnPath(fields.return_to, "/tasks"));
}

/** Tick or untick a task (or set any status) from a list. */
export async function setTaskStatus(form: FormData): Promise<void> {
  const { id, status } = formFields(form);
  await request<Task>(`/api/tasks/${encodeURIComponent(id ?? "")}`, {
    method: "PATCH",
    body: { status: status as TaskStatus },
  });
  revalidatePath("/", "layout");
}

export async function deleteTask(form: FormData): Promise<void> {
  const { id, return_to } = formFields(form);
  await request<void>(`/api/tasks/${encodeURIComponent(id ?? "")}`, { method: "DELETE" });
  revalidatePath("/", "layout");
  redirect(safeReturnPath(return_to, "/tasks"));
}
