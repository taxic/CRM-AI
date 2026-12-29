/**
 * Health and fitness: types, calls, unit conversion and form parsing.
 *
 * The backend stores kg, cm, metres and seconds. Units are converted only
 * here, for display and when reading forms.
 */

import { request, type Page } from "./backend";
import { FormError, type Fields } from "./forms";
import { addMonths, daysBetween, formatDay, isDayKey, type DayKey } from "./time";

export type Units = "metric" | "imperial";
export type Dimension = "mass" | "length" | "percent" | "other";
export type ExerciseKind = "strength" | "cardio" | "timed";

export interface Measurement {
  id: string;
  metric_id: string;
  measured_on: DayKey;
  value: number;
}

export interface Metric {
  id: string;
  name: string;
  dimension: Dimension;
  unit: string | null;
  archived: boolean;
  latest: Measurement | null;
  previous: Measurement | null;
}

export interface Exercise {
  id: string;
  name: string;
  kind: ExerciseKind;
  muscle_group: string | null;
  archived: boolean;
}

export interface ExerciseSummary extends Exercise {
  last_done_on: DayKey | null;
  workouts: number;
}

export interface SetValues {
  reps: number | null;
  weight_kg: number | null;
  duration_seconds: number | null;
  distance_m: number | null;
}

export interface WorkoutSet extends SetValues {
  id: string;
  exercise_id: string;
  position: number;
  done: boolean;
}

export interface Workout {
  id: string;
  performed_on: DayKey;
  name: string;
  notes: string | null;
  sets: WorkoutSet[];
}

export interface ExerciseSession {
  workout_id: string;
  performed_on: DayKey;
  sets: WorkoutSet[];
}

export interface WorkoutDetail extends Workout {
  exercises: Exercise[];
  last_time: Record<string, ExerciseSession>;
}

export type Measure = keyof SetValues;

export interface ExerciseHistory {
  exercise: Exercise;
  measure: Measure;
  best: WorkoutSet | null;
  best_on: DayKey | null;
  progress: { performed_on: DayKey; value: number }[];
  sessions: ExerciseSession[];
}

export const KIND_LABELS: Record<ExerciseKind, string> = {
  strength: "Strength (reps and weight)",
  cardio: "Cardio (time and distance)",
  timed: "Timed (such as a plank)",
};

export const MUSCLE_LABELS: Record<string, string> = {
  legs: "Legs",
  glutes: "Glutes",
  back: "Back",
  chest: "Chest",
  shoulders: "Shoulders",
  arms: "Arms",
  core: "Core",
  full_body: "Full body",
};

export interface FitnessOverview {
  weight: {
    metric_id: string;
    name: string;
    value_kg: number;
    measured_on: DayKey;
    change_kg: number | null;
    since: DayKey | null;
  } | null;
  last_workout: { id: string; name: string; performed_on: DayKey; exercises: string[] } | null;
  workouts_last_7_days: number;
  usual_days: string[];
}

const API = "/api/fitness";
const id_ = encodeURIComponent;

export const getMetrics = () => request<Metric[]>(`${API}/metrics`);
export const getMeasurements = (id: string, since?: DayKey) =>
  request<Measurement[]>(`${API}/metrics/${id_(id)}/measurements`, { query: { since } });
export const getExercises = () => request<ExerciseSummary[]>(`${API}/exercises`);
export const getExerciseHistory = (id: string) => request<ExerciseHistory>(`${API}/exercises/${id_(id)}/history`);
export const getWorkouts = (limit: number, offset = 0) =>
  request<Page<Workout>>(`${API}/workouts`, { query: { limit: String(limit), offset: String(offset) } });
export const getWorkout = (id: string) => request<WorkoutDetail>(`${API}/workouts/${id_(id)}`);
export const getLastTime = (workoutId: string, exerciseId: string) =>
  request<ExerciseSession | null>(`${API}/workouts/${id_(workoutId)}/last/${id_(exerciseId)}`);

export const getOverview = (day: DayKey) => request<FitnessOverview>(`${API}/overview`, { query: { day } });

export async function getUnits(): Promise<Units> {
  const res = await request<{ units: Units }>(`${API}/settings`);
  return res.ok ? res.data.units : "metric";
}

// --- units ------------------------------------------------------------------

type Quantity = "mass" | "length" | "distance";
// [label, how much of the stored unit one of these is, decimals shown]
const SCALES: Record<Quantity, Record<Units, [string, number, number]>> = {
  mass: { metric: ["kg", 1, 2], imperial: ["lb", 0.45359237, 1] },
  length: { metric: ["cm", 1, 1], imperial: ["in", 2.54, 2] },
  distance: { metric: ["km", 1000, 2], imperial: ["mi", 1609.344, 2] },
};

/** A number with at most `decimals` decimals and no trailing zeros. */
export function trim(value: number, decimals: number): string {
  return String(Number(value.toFixed(decimals)));
}

export const unitLabel = (q: Quantity, units: Units) => SCALES[q][units][0];
export const toDisplay = (q: Quantity, stored: number, units: Units) => stored / SCALES[q][units][1];
export const toStored = (q: Quantity, shown: number, units: Units) => {
  const factor = SCALES[q][units][1];
  return factor === 1 ? shown : Number((shown * factor).toFixed(3));
};
export const formatQuantity = (q: Quantity, stored: number, units: Units) =>
  trim(toDisplay(q, stored, units), SCALES[q][units][2]);

export function metricUnit(m: Pick<Metric, "dimension" | "unit">, units: Units): string {
  if (m.dimension === "mass" || m.dimension === "length") return unitLabel(m.dimension, units);
  return m.dimension === "percent" ? "%" : (m.unit ?? "");
}

/** A metric's stored value as the number shown to the user. */
export function metricNumber(m: Pick<Metric, "dimension">, stored: number, units: Units): number {
  const q = m.dimension;
  return q === "mass" || q === "length" ? Number(formatQuantity(q, stored, units)) : Number(trim(stored, 2));
}

export function withUnit(value: string | number, unit: string): string {
  return unit === "%" ? `${value}%` : `${value} ${unit}`.trim();
}

/** The change since the previous measurement: "−0.6 kg since 1 Dec". */
export function changeText(m: Metric, units: Units): string | null {
  if (!m.latest || !m.previous) return null;
  const diff = metricNumber(m, m.latest.value, units) - metricNumber(m, m.previous.value, units);
  const since = `since ${shortDay(m.previous.measured_on)}`;
  const size = trim(Math.abs(diff), 2);
  if (size === "0") return `No change ${since}`;
  return `${diff > 0 ? "+" : "−"}${withUnit(size, metricUnit(m, units))} ${since}`;
}

/** "−2.1 kg since 28 Nov", or null with a single measurement. */
export function weightTrend(weight: NonNullable<FitnessOverview["weight"]>, units: Units): string | null {
  if (weight.change_kg === null || !weight.since) return null;
  const size = formatQuantity("mass", Math.abs(weight.change_kg), units);
  const since = `since ${shortDay(weight.since)}`;
  if (size === "0") return `no change ${since}`;
  return `${weight.change_kg > 0 ? "+" : "−"}${size} ${unitLabel("mass", units)} ${since}`;
}

export function formatDuration(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  return [h ? `${h} h` : "", m ? `${m} min` : "", s ? `${s} s` : ""].filter(Boolean).join(" ") || "0 s";
}

/** "8 × 40 kg", "12 reps", "5 km in 25 min". */
export function formatSet(set: SetValues, units: Units): string {
  const weight = set.weight_kg ? withUnit(formatQuantity("mass", set.weight_kg, units), unitLabel("mass", units)) : "";
  if (set.reps !== null) return weight ? `${set.reps} × ${weight}` : `${set.reps} ${set.reps === 1 ? "rep" : "reps"}`;
  const time = set.duration_seconds ? formatDuration(set.duration_seconds) : "";
  if (set.distance_m) {
    const distance = `${formatQuantity("distance", set.distance_m, units)} ${unitLabel("distance", units)}`;
    return time ? `${distance} in ${time}` : distance;
  }
  return weight ? `${time} with ${weight}` : time;
}

/** What an exercise's progress chart plots. */
export function measureScale(measure: Measure, units: Units): { label: string; unit: string; convert: (v: number) => number } {
  switch (measure) {
    case "weight_kg":
      return {
        label: "Heaviest set",
        unit: unitLabel("mass", units),
        convert: (v) => Number(formatQuantity("mass", v, units)),
      };
    case "distance_m":
      return {
        label: "Longest distance",
        unit: unitLabel("distance", units),
        convert: (v) => Number(formatQuantity("distance", v, units)),
      };
    case "duration_seconds":
      return { label: "Longest time", unit: "min", convert: (v) => Number(trim(v / 60, 2)) };
    case "reps":
      return { label: "Most reps in a set", unit: "reps", convert: (v) => v };
  }
}

/** "Squat, Bench press and 2 more · 9 sets". */
export function workoutSummary(workout: Workout, names: Map<string, string>): string {
  const done = workout.sets.filter((s) => s.done);
  if (done.length === 0) return workout.sets.length ? "Not started" : "Nothing logged yet";
  const exercises = [...new Set(done.map((s) => names.get(s.exercise_id) ?? "Exercise"))];
  const shown = exercises.slice(0, 3).join(", ") + (exercises.length > 3 ? ` and ${exercises.length - 3} more` : "");
  return `${shown} · ${done.length} ${done.length === 1 ? "set" : "sets"}`;
}

/** Sets grouped by exercise, in the order the exercises were first added. */
export function groupSets(sets: WorkoutSet[]): { exerciseId: string; sets: WorkoutSet[] }[] {
  const groups = new Map<string, WorkoutSet[]>();
  for (const s of sets) groups.set(s.exercise_id, [...(groups.get(s.exercise_id) ?? []), s]);
  return [...groups].map(([exerciseId, items]) => ({ exerciseId, sets: items }));
}

export function shortDay(day: DayKey): string {
  return formatDay(day, { day: "numeric", month: "short" });
}

export function pastDay(day: DayKey, today: DayKey): string {
  const n = daysBetween(day, today);
  if (n === 0) return "today";
  if (n === 1) return "yesterday";
  if (n > 1 && n < 7) return `${n} days ago`;
  return formatDay(day, { day: "numeric", month: "short", ...(day.slice(0, 4) === today.slice(0, 4) ? {} : { year: "numeric" }) });
}

// --- chart ranges --------------------------------------------------------------

export const RANGES = [
  { key: "1m", label: "1 month", months: 1 },
  { key: "3m", label: "3 months", months: 3 },
  { key: "1y", label: "1 year", months: 12 },
  { key: "all", label: "All", months: null },
] as const;

export type Range = (typeof RANGES)[number];

export function rangeFor(key: string | undefined): Range {
  return RANGES.find((r) => r.key === key) ?? RANGES[1];
}

export function rangeStart(range: Range, today: DayKey): DayKey | undefined {
  return range.months === null ? undefined : addMonths(today, -range.months);
}

// --- forms --------------------------------------------------------------------

/** A number as typed on a phone: "71.4" or "71,4". Null when empty. */
export function parseNumber(value: string | undefined, label: string): number | null {
  const text = (value ?? "").trim();
  if (!text) return null;
  if (!/^\d*[.,]?\d+$|^\d+[.,]$/.test(text)) throw new FormError(`${label}: "${text}" is not a number`);
  return Number(text.replace(",", "."));
}

function day(fields: Fields, name: string): DayKey {
  const v = fields[name]?.trim();
  if (!isDayKey(v)) throw new FormError("Date is required");
  return v;
}

export function measurementsPayload(fields: Fields, metrics: Metric[], units: Units) {
  const items = [];
  for (const m of metrics) {
    const value = parseNumber(fields[`metric_${m.id}`], m.name);
    if (value === null) continue;
    const q = m.dimension;
    items.push({ metric_id: m.id, value: q === "mass" || q === "length" ? toStored(q, value, units) : value });
  }
  if (items.length === 0) throw new FormError("Fill in at least one measurement");
  return { measured_on: day(fields, "measured_on"), items };
}

export function metricPayload(fields: Fields) {
  const name = fields.name?.trim();
  if (!name) throw new FormError("Name is required");
  const dimension = fields.dimension ?? "length";
  const unit = fields.unit?.trim();
  if (dimension === "other" && !unit) throw new FormError("Type the unit, for example bpm");
  return { name, dimension, unit: dimension === "other" ? unit : null };
}

export function exercisePayload(fields: Fields) {
  const name = fields.name?.trim();
  if (!name) throw new FormError("Name is required");
  return { name, kind: fields.kind ?? "strength", muscle_group: fields.muscle_group || null };
}

/** The text shown in a set's inputs. */
export function setInputs(set: SetValues | null | undefined, units: Units) {
  const time = set?.duration_seconds ?? null;
  return {
    reps: set?.reps?.toString() ?? "",
    weight: set?.weight_kg ? formatQuantity("mass", set.weight_kg, units) : "",
    distance: set?.distance_m ? formatQuantity("distance", set.distance_m, units) : "",
    minutes: time === null ? "" : String(Math.floor(time / 60)),
    seconds: time === null || time % 60 === 0 ? "" : String(time % 60),
  };
}

/** The numbers typed for a set. Weight is in the exercise's units. */
export function setPayload(fields: Fields, kind: ExerciseKind, units: Units): Partial<SetValues> {
  const duration = () => {
    const total = (parseNumber(fields.minutes, "Minutes") ?? 0) * 60 + (parseNumber(fields.seconds, "Seconds") ?? 0);
    return total ? Math.round(total) : null;
  };
  const weight = parseNumber(fields.weight, "Weight");
  const weight_kg = weight ? toStored("mass", weight, units) : null;
  if (kind === "strength") {
    const reps = parseNumber(fields.reps, "Reps");
    if (!reps) throw new FormError("Reps are needed");
    if (!Number.isInteger(reps)) throw new FormError("Reps must be a whole number");
    return { reps, weight_kg };
  }
  const duration_seconds = duration();
  if (kind === "timed") {
    if (!duration_seconds) throw new FormError("A time is needed");
    return { duration_seconds, weight_kg };
  }
  const distance = parseNumber(fields.distance, "Distance");
  if (!duration_seconds && !distance) throw new FormError("A time or distance is needed");
  return { duration_seconds, distance_m: distance ? toStored("distance", distance, units) : null };
}

/**
 * Like setPayload, but keeps the stored value of every field whose text was
 * not edited, so that saving a set shown in lb never shifts a weight in kg.
 */
export function setUpdatePayload(fields: Fields, kind: ExerciseKind, units: Units, stored: SetValues): Partial<SetValues> {
  const payload = setPayload(fields, kind, units);
  const before = setInputs(stored, units);
  const same = (name: keyof typeof before) => (fields[name] ?? "").trim() === before[name];
  if ("weight_kg" in payload && same("weight")) payload.weight_kg = stored.weight_kg;
  if ("distance_m" in payload && same("distance")) payload.distance_m = stored.distance_m;
  return payload;
}
