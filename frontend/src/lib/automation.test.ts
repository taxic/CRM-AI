import { describe, expect, it } from "vitest";
import { automationPayload, notificationHref, reminderPayload, snoozeOptions, type Notification } from "./automation";
import { FormError } from "./forms";

describe("automationPayload", () => {
  it("builds a daily schedule from the weekday checkboxes", () => {
    expect(
      automationPayload({
        name: " Morning ",
        message: "What is overdue?",
        action: "assistant",
        schedule: "daily",
        time_of_day: "08:00",
        timezone: "Europe/London",
        enabled: "on",
        wd0: "on",
        wd4: "on",
      }),
    ).toEqual({
      name: "Morning",
      message: "What is overdue?",
      action: "assistant",
      schedule: "daily",
      timezone: "Europe/London",
      enabled: true,
      time_of_day: "08:00",
      weekdays: [0, 4],
      interval_minutes: null,
    });
  });

  it("builds an interval schedule", () => {
    const body = automationPayload({ name: "x", message: "y", schedule: "interval", interval_minutes: "30" });
    expect(body).toMatchObject({ schedule: "interval", interval_minutes: 30, time_of_day: null, enabled: false });
    expect(body.action).toBe("notify");
  });

  it("rejects incomplete schedules", () => {
    const base = { name: "x", message: "y", schedule: "daily", time_of_day: "08:00" };
    expect(() => automationPayload(base)).toThrow("Pick at least one day");
    expect(() => automationPayload({ ...base, time_of_day: "", wd1: "on" })).toThrow("Time is required");
    expect(() => automationPayload({ name: "x", message: "y", schedule: "interval", interval_minutes: "2" })).toThrow(
      FormError,
    );
    expect(() => automationPayload({ name: "x", message: " " })).toThrow("Message is required");
  });
});

describe("reminderPayload", () => {
  const now = new Date("2026-12-01T10:00:00Z");

  it("converts the local time to an instant", () => {
    expect(
      reminderPayload({ date: "2026-12-02", time: "09:30", timezone: "Europe/Madrid", entity_type: "task", entity_id: "t1" }, now),
    ).toEqual({ remind_at: "2026-12-02T08:30:00.000Z", note: null, entity_type: "task", entity_id: "t1" });
  });

  it("needs a future time, and a title when not about a record", () => {
    expect(() => reminderPayload({ date: "2026-12-01", time: "09:00", timezone: "UTC", title: "x" }, now)).toThrow(
      "future",
    );
    expect(() => reminderPayload({ date: "2026-12-02", time: "09:00", timezone: "UTC" }, now)).toThrow("what to be");
  });
});

describe("snoozeOptions", () => {
  it("offers tomorrow morning in the viewer's zone", () => {
    const opts = snoozeOptions(new Date("2026-12-01T23:30:00Z"), "Europe/Madrid");
    expect(opts.map((o) => o.label)).toEqual(["1 hour", "3 hours", "Tomorrow 08:00"]);
    // 00:30 on 2 Dec in Madrid already; "tomorrow" is 3 Dec at 08:00 (07:00 UTC).
    expect(opts[2].until).toBe("2026-12-03T07:00:00.000Z");
  });
});

describe("notificationHref", () => {
  const base = {
    entity_type: null,
    entity_id: null,
    conversation_id: null,
    automation_id: null,
  } as unknown as Notification;

  it("prefers the record, then the assistant run, then the automation", () => {
    expect(notificationHref({ ...base, entity_type: "task", entity_id: "t1", automation_id: "a" })).toBe("/tasks/t1");
    expect(notificationHref({ ...base, conversation_id: "c1", automation_id: "a" })).toBe("/assistant?c=c1");
    expect(notificationHref({ ...base, automation_id: "a1" })).toBe("/automations/a1");
    expect(notificationHref(base)).toBeNull();
  });
});

describe("briefing automations", () => {
  it("need no message and link to Today", () => {
    const body = automationPayload({
      name: "Morning briefing",
      action: "briefing",
      schedule: "daily",
      time_of_day: "07:30",
      timezone: "Europe/Madrid",
      wd0: "on",
      enabled: "on",
    });
    expect(body).toMatchObject({ action: "briefing", message: "Daily briefing", weekdays: [0] });
    expect(notificationHref({ kind: "briefing", automation_id: "a" } as Notification)).toBe("/today");
  });
});
