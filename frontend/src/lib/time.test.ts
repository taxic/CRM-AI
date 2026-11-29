import { describe, expect, it } from "vitest";
import {
  addDays,
  addMonths,
  dayKey,
  isDayKey,
  isValidTimeZone,
  timeOfDay,
  viewDays,
  weekdayIndex,
  zonedToUtc,
} from "./time";
import { buildRule, describeRule, parseRule } from "./recurrence";

describe("zonedToUtc", () => {
  it("converts wall-clock time in a zone to an instant", () => {
    expect(zonedToUtc("2026-12-01T09:00", "UTC").toISOString()).toBe("2026-12-01T09:00:00.000Z");
    expect(zonedToUtc("2026-12-01T09:00", "Europe/London").toISOString()).toBe(
      "2026-12-01T09:00:00.000Z",
    );
    expect(zonedToUtc("2026-07-01T09:00", "Europe/London").toISOString()).toBe(
      "2026-07-01T08:00:00.000Z",
    );
    expect(zonedToUtc("2026-12-01T09:00", "America/New_York").toISOString()).toBe(
      "2026-12-01T14:00:00.000Z",
    );
    expect(zonedToUtc("2026-12-01", "Asia/Tokyo").toISOString()).toBe("2026-11-30T15:00:00.000Z");
  });

  it("handles daylight-saving edges", () => {
    // London springs forward at 01:00 on 29 March 2026: 01:30 does not exist.
    expect(zonedToUtc("2026-03-29T00:30", "Europe/London").toISOString()).toBe(
      "2026-03-29T00:30:00.000Z",
    );
    expect(zonedToUtc("2026-03-29T02:30", "Europe/London").toISOString()).toBe(
      "2026-03-29T01:30:00.000Z",
    );
    const gap = zonedToUtc("2026-03-29T01:30", "Europe/London");
    expect(["2026-03-29T00:30:00.000Z", "2026-03-29T01:30:00.000Z"]).toContain(gap.toISOString());
  });

  it("rejects malformed input", () => {
    expect(() => zonedToUtc("tomorrow", "UTC")).toThrow();
  });
});

describe("day keys", () => {
  it("finds the day of an instant in a zone", () => {
    expect(dayKey("2026-11-30T15:00:00Z", "Asia/Tokyo")).toBe("2026-12-01");
    expect(dayKey("2026-11-30T15:00:00Z", "America/Los_Angeles")).toBe("2026-11-30");
    expect(timeOfDay("2026-12-01T00:05:00Z", "UTC")).toBe("00:05");
  });

  it("does date arithmetic", () => {
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
    expect(addDays("2026-03-01", -1)).toBe("2026-02-28");
    expect(addMonths("2026-01-31", 1)).toBe("2026-02-28");
    expect(addMonths("2026-12-15", -12)).toBe("2025-12-15");
    expect(weekdayIndex("2026-11-30")).toBe(0); // Monday
    expect(weekdayIndex("2026-11-29")).toBe(6); // Sunday
  });

  it("lays out week and month views starting on Monday", () => {
    const week = viewDays("week", "2026-12-03");
    expect(week[0]).toBe("2026-11-30");
    expect(week).toHaveLength(7);
    const month = viewDays("month", "2026-12-17");
    expect(month[0]).toBe("2026-11-30");
    expect(month).toHaveLength(42);
    expect(month).toContain("2026-12-31");
  });

  it("validates input", () => {
    expect(isDayKey("2026-12-01")).toBe(true);
    expect(isDayKey("2026-13-01")).toBe(false);
    expect(isDayKey("../x")).toBe(false);
    expect(isValidTimeZone("Europe/Paris")).toBe(true);
    expect(isValidTimeZone("Mars/Base")).toBe(false);
  });
});

describe("repeat rules", () => {
  it("round-trips presets", () => {
    expect(buildRule("none", null)).toBeNull();
    expect(buildRule("weekly", null)).toBe("FREQ=WEEKLY");
    const rule = buildRule("weekdays", "2027-03-31");
    expect(rule).toBe("FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;UNTIL=20270331T235959");
    expect(parseRule(rule)).toEqual({ preset: "weekdays", until: "2027-03-31", rule });
  });

  it("keeps rules it does not recognise", () => {
    const parsed = parseRule("FREQ=MONTHLY;BYDAY=1MO");
    expect(parsed.preset).toBe("custom");
    expect(buildRule("custom", null, parsed.rule)).toBe("FREQ=MONTHLY;BYDAY=1MO");
    expect(describeRule("FREQ=MONTHLY;BYDAY=1MO")).toBe("Repeats: FREQ=MONTHLY;BYDAY=1MO");
    expect(describeRule("FREQ=DAILY")).toBe("Every day");
    expect(describeRule(null)).toBeNull();
  });
});
