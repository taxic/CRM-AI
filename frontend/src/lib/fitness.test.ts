import { describe, expect, it } from "vitest";
import { nearestIndex, niceTicks } from "./chart";
import {
  changeText,
  formatDuration,
  formatSet,
  groupSets,
  measurementsPayload,
  metricPayload,
  parseNumber,
  pastDay,
  rangeFor,
  rangeStart,
  setInputs,
  setPayload,
  setUpdatePayload,
  toStored,
  weightTrend,
  workoutSummary,
  type Metric,
  type SetValues,
  type WorkoutSet,
} from "./fitness";

const none: SetValues = { reps: null, weight_kg: null, duration_seconds: null, distance_m: null };
const metric = (over: Partial<Metric> = {}): Metric => ({
  id: "w",
  name: "Weight",
  dimension: "mass",
  unit: null,
  archived: false,
  latest: null,
  previous: null,
  ...over,
});
const row = (id: string, exercise_id: string, done = true): WorkoutSet => ({
  ...none,
  id,
  exercise_id,
  reps: 5,
  position: 1,
  done,
});

describe("numbers typed on a phone", () => {
  it("accepts a point or a comma", () => {
    expect(parseNumber("71.4", "Weight")).toBe(71.4);
    expect(parseNumber(" 71,4 ", "Weight")).toBe(71.4);
    expect(parseNumber(".5", "Weight")).toBe(0.5);
    expect(parseNumber("", "Weight")).toBeNull();
  });
  it("rejects anything else", () => {
    for (const bad of ["-3", "1.2.3", "abc", "1e5"]) expect(() => parseNumber(bad, "Weight")).toThrow("not a number");
  });
});

describe("units", () => {
  it("shows what was typed after a round trip", () => {
    for (const lb of [45, 88.5, 157.4, 225]) {
      const weight_kg = toStored("mass", lb, "imperial");
      expect(setInputs({ ...none, reps: 1, weight_kg }, "imperial").weight).toBe(String(lb));
    }
  });
  it("converts measurements by dimension", () => {
    const metrics = [metric(), metric({ id: "f", name: "Body fat", dimension: "percent" })];
    const fields = { measured_on: "2026-12-10", metric_w: "150", metric_f: "22,5" };
    expect(measurementsPayload(fields, metrics, "imperial").items).toEqual([
      { metric_id: "w", value: 68.039 },
      { metric_id: "f", value: 22.5 },
    ]);
  });
  it("does not shift a stored weight that was not edited", () => {
    const stored = { ...none, reps: 8, weight_kg: 40 };
    const fields = { ...setInputs(stored, "imperial"), reps: "9" };
    expect(setUpdatePayload(fields, "strength", "imperial", stored)).toEqual({ reps: 9, weight_kg: 40 });
    expect(setUpdatePayload({ ...fields, weight: "100" }, "strength", "imperial", stored).weight_kg).toBe(45.359);
  });
});

describe("forms", () => {
  it("needs at least one measurement and a date", () => {
    expect(() => measurementsPayload({ measured_on: "2026-12-10" }, [metric()], "metric")).toThrow("at least one");
    expect(() => measurementsPayload({ metric_w: "70" }, [metric()], "metric")).toThrow("Date is required");
  });
  it("reads a set by the kind of exercise", () => {
    expect(setPayload({ reps: "8", weight: "" }, "strength", "metric")).toEqual({ reps: 8, weight_kg: null });
    expect(setPayload({ distance: "5", minutes: "25", seconds: "30" }, "cardio", "metric")).toEqual({
      distance_m: 5000,
      duration_seconds: 1530,
    });
    expect(setPayload({ seconds: "45" }, "timed", "metric")).toEqual({ duration_seconds: 45, weight_kg: null });
    expect(() => setPayload({ weight: "40" }, "strength", "metric")).toThrow("Reps");
    expect(() => setPayload({ reps: "7.5" }, "strength", "metric")).toThrow("whole number");
    expect(() => setPayload({}, "cardio", "metric")).toThrow("time or distance");
  });
  it("needs a unit only for other metrics", () => {
    expect(metricPayload({ name: "Neck", dimension: "length" })).toEqual({ name: "Neck", dimension: "length", unit: null });
    expect(() => metricPayload({ name: "Pulse", dimension: "other" })).toThrow("unit");
  });
});

describe("text", () => {
  it("describes sets", () => {
    expect(formatSet({ ...none, reps: 8, weight_kg: 42.5 }, "metric")).toBe("8 × 42.5 kg");
    expect(formatSet({ ...none, reps: 1 }, "metric")).toBe("1 rep");
    expect(formatSet({ ...none, distance_m: 5000, duration_seconds: 1500 }, "metric")).toBe("5 km in 25 min");
    expect(formatSet({ ...none, duration_seconds: 90 }, "metric")).toBe("1 min 30 s");
    expect(formatDuration(3660)).toBe("1 h 1 min");
  });
  it("describes the change since last time", () => {
    const at = (measured_on: string, value: number) => ({ id: "x", metric_id: "w", measured_on, value });
    const m = metric({ latest: at("2026-12-10", 71.4), previous: at("2026-12-01", 72) });
    expect(changeText(m, "metric")).toBe("−0.6 kg since 1 Dec");
    expect(changeText({ ...m, latest: at("2026-12-10", 72) }, "metric")).toBe("No change since 1 Dec");
    expect(changeText({ ...m, previous: null }, "metric")).toBeNull();
  });
  it("describes the weight trend for Today", () => {
    const w = { metric_id: "w", name: "Weight", value_kg: 70, measured_on: "2026-12-28", change_kg: -2, since: "2026-11-28" };
    expect(weightTrend(w, "metric")).toBe("−2 kg since 28 Nov");
    expect(weightTrend(w, "imperial")).toBe("−4.4 lb since 28 Nov");
    expect(weightTrend({ ...w, change_kg: null, since: null }, "metric")).toBeNull();
  });
  it("summarises a workout from what was done", () => {
    const names = new Map([["a", "Squat"], ["b", "Lunge"]]);
    const w = { id: "1", performed_on: "2026-12-10", name: "Legs", notes: null };
    expect(workoutSummary({ ...w, sets: [row("1", "a"), row("2", "a"), row("3", "b", false)] }, names)).toBe("Squat · 2 sets");
    expect(workoutSummary({ ...w, sets: [row("1", "a", false)] }, names)).toBe("Not started");
  });
  it("groups sets by exercise in the order they were added", () => {
    const groups = groupSets([row("1", "b"), row("2", "a"), row("3", "b")]);
    expect(groups.map((g) => [g.exerciseId, g.sets.length])).toEqual([["b", 2], ["a", 1]]);
  });
  it("names recent days", () => {
    expect(pastDay("2026-12-10", "2026-12-10")).toBe("today");
    expect(pastDay("2026-12-07", "2026-12-10")).toBe("3 days ago");
    expect(pastDay("2025-12-07", "2026-12-10")).toContain("2025");
  });
});

describe("chart", () => {
  it("covers the values with round ticks", () => {
    expect(niceTicks(70.9, 73.5)).toEqual([70, 71, 72, 73, 74]);
    const flat = niceTicks(70, 70);
    expect(flat[0]).toBeLessThan(70);
    expect(flat[flat.length - 1]).toBeGreaterThan(70);
  });
  it("finds the nearest point", () => expect(nearestIndex([0, 50, 100], 70)).toBe(1));
  it("knows its periods", () => {
    expect(rangeStart(rangeFor("1m"), "2026-12-29")).toBe("2026-11-29");
    expect(rangeFor("junk").key).toBe("3m");
    expect(rangeStart(rangeFor("all"), "2026-12-29")).toBeUndefined();
  });
});
