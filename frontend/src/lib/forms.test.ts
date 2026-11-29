import { describe, expect, it } from "vitest";
import { eventFormValues, eventPayload, safeReturnPath, taskPayload } from "./forms";

describe("taskPayload", () => {
  it("converts the due date in the viewer's zone", () => {
    const p = taskPayload({
      title: " Pay rent ",
      due_date: "2026-12-01",
      due_time: "09:30",
      timezone: "America/New_York",
      priority: "high",
    });
    expect(p).toMatchObject({ title: "Pay rent", due_at: "2026-12-01T14:30:00.000Z", priority: "high" });
    expect(p).not.toHaveProperty("status");
  });

  it("defaults to the end of the day, and allows no due date", () => {
    expect(taskPayload({ title: "x", due_date: "2026-12-01", timezone: "UTC" }).due_at).toBe(
      "2026-12-01T23:59:00.000Z",
    );
    expect(taskPayload({ title: "x", timezone: "UTC" }).due_at).toBeNull();
  });

  it("rejects bad input", () => {
    expect(() => taskPayload({ title: "  " })).toThrow("Title");
    expect(() => taskPayload({ title: "x", timezone: "Nope/Zone" })).toThrow("time zone");
  });
});

describe("eventPayload", () => {
  it("builds a timed, repeating event", () => {
    const p = eventPayload({
      title: "Standup",
      start_date: "2026-12-07",
      start_time: "09:00",
      end_date: "2026-12-07",
      end_time: "09:15",
      timezone: "Europe/Berlin",
      repeat: "weekdays",
      repeat_until: "2027-01-31",
    });
    expect(p.starts_at).toBe("2026-12-07T08:00:00.000Z");
    expect(p.ends_at).toBe("2026-12-07T08:15:00.000Z");
    expect(p.recurrence_rule).toBe("FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;UNTIL=20270131T235959");
    expect(p.all_day).toBe(false);
  });

  it("builds an all-day event covering whole local days", () => {
    const p = eventPayload({
      title: "Holiday",
      all_day: "on",
      start_date: "2026-12-24",
      end_date: "2026-12-26",
      timezone: "Asia/Tokyo",
    });
    expect(p.starts_at).toBe("2026-12-23T15:00:00.000Z");
    expect(p.ends_at).toBe("2026-12-26T15:00:00.000Z");
    expect(p.recurrence_rule).toBeNull();
    // And reads back as the same days.
    expect(eventFormValues({ ...p, all_day: true })).toMatchObject({
      start_date: "2026-12-24",
      end_date: "2026-12-26",
    });
  });

  it("rejects an end before the start", () => {
    expect(() =>
      eventPayload({
        title: "x",
        start_date: "2026-12-07",
        start_time: "10:00",
        end_date: "2026-12-07",
        end_time: "09:00",
        timezone: "UTC",
      }),
    ).toThrow("ends before");
  });
});

it("only returns to local paths", () => {
  expect(safeReturnPath("/tasks?view=done", "/")).toBe("/tasks?view=done");
  expect(safeReturnPath("//evil.example", "/tasks")).toBe("/tasks");
  expect(safeReturnPath("https://evil.example", "/tasks")).toBe("/tasks");
});
