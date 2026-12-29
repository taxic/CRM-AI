"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { request, type Result } from "@/lib/backend";
import {
  exercisePayload,
  getMetrics,
  getWorkout,
  measurementsPayload,
  metricPayload,
  setPayload,
  setUpdatePayload,
  type Exercise,
  type ExerciseKind,
  type Workout,
} from "@/lib/fitness";
import { FormError, formFields, type Fields } from "@/lib/forms";
import { dayKey, isDayKey } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";

export interface FormState {
  error: string | null;
  /** Bumped on each success, so a form can clear itself. */
  saved: number;
  /** What was typed, kept when saving failed. */
  fields: Fields;
}

const API = "/api/fitness";
const id_ = (v: string | undefined) => encodeURIComponent(v ?? "");

/** Run a form's save; validation and backend errors go back to the form. */
async function save(
  prev: FormState,
  form: FormData,
  run: (fields: Fields) => Promise<Result<unknown>>,
): Promise<FormState> {
  const fields = formFields(form);
  try {
    const res = await run(fields);
    if (!res.ok) return { ...prev, error: res.error, fields };
  } catch (err) {
    if (err instanceof FormError) return { ...prev, error: err.message, fields };
    throw err;
  }
  revalidatePath("/fitness", "layout");
  return { error: null, saved: prev.saved + 1, fields: {} };
}

function failed(path: string, res: Result<unknown>): void {
  if (!res.ok) redirect(`${path}?error=${encodeURIComponent(res.error)}`);
}

export async function setUnits(form: FormData): Promise<void> {
  const res = await request(`${API}/settings`, { method: "PUT", body: { units: formFields(form).units } });
  failed("/fitness", res);
  revalidatePath("/fitness", "layout");
}

// --- measurements ---------------------------------------------------------------

export async function saveMeasurements(prev: FormState, form: FormData): Promise<FormState> {
  return save(prev, form, async (fields) => {
    const metrics = await getMetrics();
    if (!metrics.ok) return metrics;
    // The units the form was shown in, even if they were switched meanwhile.
    const units = fields.units === "imperial" ? "imperial" : "metric";
    return request(`${API}/measurements`, {
      method: "POST",
      body: measurementsPayload(fields, metrics.data, units),
    });
  });
}

export async function deleteMeasurement(form: FormData): Promise<void> {
  const { id, metric_id } = formFields(form);
  const res = await request(`${API}/measurements/${id_(id)}`, { method: "DELETE" });
  failed(`/fitness/metrics/${id_(metric_id)}`, res);
  revalidatePath("/fitness", "layout");
}

export async function createMetric(prev: FormState, form: FormData): Promise<FormState> {
  return save(prev, form, async (fields) =>
    request(`${API}/metrics`, { method: "POST", body: metricPayload(fields) }),
  );
}

export async function setMetricHidden(form: FormData): Promise<void> {
  const { id, hidden } = formFields(form);
  const res = await request(`${API}/metrics/${id_(id)}`, { method: "PATCH", body: { archived: hidden === "yes" } });
  failed(`/fitness/metrics/${id_(id)}`, res);
  revalidatePath("/fitness", "layout");
}

// --- exercises --------------------------------------------------------------------

export async function createExercise(prev: FormState, form: FormData): Promise<FormState> {
  let created: Exercise | null = null;
  const state = await save(prev, form, async (fields) => {
    const res = await request<Exercise>(`${API}/exercises`, { method: "POST", body: exercisePayload(fields) });
    if (res.ok) created = res.data;
    return res;
  });
  // Added from a workout: go straight to logging it there.
  const workout = formFields(form).workout_id;
  if (created && workout) redirect(`/fitness/workouts/${id_(workout)}?exercise=${(created as Exercise).id}`);
  return state;
}

export async function setExerciseHidden(form: FormData): Promise<void> {
  const { id, hidden } = formFields(form);
  const res = await request(`${API}/exercises/${id_(id)}`, { method: "PATCH", body: { archived: hidden === "yes" } });
  failed(`/fitness/exercises/${id_(id)}`, res);
  revalidatePath("/fitness", "layout");
}

// --- workouts -----------------------------------------------------------------------

/** Start a workout, or repeat one (copy_from), and open it. */
export async function startWorkout(form: FormData): Promise<void> {
  const fields = formFields(form);
  const today = dayKey(new Date(), await viewerTimeZone());
  const res = await request<Workout>(`${API}/workouts`, {
    method: "POST",
    body: {
      performed_on: isDayKey(fields.performed_on) ? fields.performed_on : today,
      name: fields.name?.trim() || null,
      copy_from: fields.copy_from || null,
    },
  });
  if (!res.ok) return failed("/fitness", res);
  revalidatePath("/fitness", "layout");
  redirect(`/fitness/workouts/${res.data.id}`);
}

export async function updateWorkout(prev: FormState, form: FormData): Promise<FormState> {
  return save(prev, form, async (fields) => {
    if (!isDayKey(fields.performed_on)) throw new FormError("Date is required");
    if (!fields.name?.trim()) throw new FormError("Name is required");
    return request(`${API}/workouts/${id_(fields.id)}`, {
      method: "PATCH",
      body: { performed_on: fields.performed_on, name: fields.name.trim(), notes: fields.notes?.trim() || null },
    });
  });
}

export async function deleteWorkout(form: FormData): Promise<void> {
  const { id } = formFields(form);
  const res = await request(`${API}/workouts/${id_(id)}`, { method: "DELETE" });
  failed(`/fitness/workouts/${id_(id)}`, res);
  revalidatePath("/fitness", "layout");
  redirect("/fitness");
}

export async function addSet(prev: FormState, form: FormData): Promise<FormState> {
  return save(prev, form, async (fields) => {
    const units = fields.units === "imperial" ? "imperial" : "metric";
    return request(`${API}/workouts/${id_(fields.workout_id)}/sets`, {
      method: "POST",
      body: { exercise_id: fields.exercise_id, ...setPayload(fields, fields.kind as ExerciseKind, units) },
    });
  });
}

/** Save an edited set. Saving a set copied from an earlier workout marks it done. */
export async function updateSet(prev: FormState, form: FormData): Promise<FormState> {
  return save(prev, form, async (fields) => {
    if (fields.intent === "delete") return request(`${API}/sets/${id_(fields.id)}`, { method: "DELETE" });
    const workout = await getWorkout(fields.workout_id ?? "");
    if (!workout.ok) return workout;
    const stored = workout.data.sets.find((s) => s.id === fields.id);
    if (!stored) throw new FormError("This set was removed. Reload the page.");
    const units = fields.units === "imperial" ? "imperial" : "metric";
    return request(`${API}/sets/${id_(fields.id)}`, {
      method: "PATCH",
      body: { ...setUpdatePayload(fields, fields.kind as ExerciseKind, units, stored), done: true },
    });
  });
}
