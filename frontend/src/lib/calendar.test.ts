import { describe, expect, it } from "vitest";
import type { Occurrence, Task } from "./backend";
import { itemsByDay, rangeFor } from "./calendar";

const occ = (o: Partial<Occurrence>): Occurrence => ({
  event_id: "e",
  title: "Event",
  location: null,
  starts_at: "2026-12-01T09:00:00Z",
  ends_at: "2026-12-01T10:00:00Z",
  all_day: false,
  timezone: "UTC",
  status: "confirmed",
  recurring: false,
  project_id: null,
  ...o,
});

const days = ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"];

describe("itemsByDay", () => {
  it("places timed events in the viewer's zone", () => {
    // 23:30 UTC on 1 Dec is 08:30 on 2 Dec in Tokyo.
    const o = occ({ starts_at: "2026-12-01T23:30:00Z", ends_at: "2026-12-02T00:30:00Z" });
    const utc = itemsByDay(days, [o], [], "UTC");
    expect(utc.get("2026-12-01")!.map((i) => i.label)).toEqual(["23:30"]);
    expect(utc.get("2026-12-02")!.map((i) => i.label)).toEqual(["cont."]);
    const tokyo = itemsByDay(days, [o], [], "Asia/Tokyo");
    expect(tokyo.get("2026-12-01")).toEqual([]);
    expect(tokyo.get("2026-12-02")!.map((i) => i.label)).toEqual(["08:30"]);
  });

  it("keeps all-day events on their own dates, end exclusive", () => {
    // 1-2 Dec in Tokyo, viewed from New York.
    const o = occ({
      all_day: true,
      timezone: "Asia/Tokyo",
      starts_at: "2026-11-30T15:00:00Z",
      ends_at: "2026-12-02T15:00:00Z",
    });
    const items = itemsByDay(days, [o], [], "America/New_York");
    expect(days.filter((d) => items.get(d)!.length)).toEqual(["2026-12-01", "2026-12-02"]);
  });

  it("orders all-day, timed, then tasks", () => {
    const task = { id: "t", title: "Task", due_at: "2026-12-01T12:00:00Z" } as Task;
    const items = itemsByDay(
      days,
      [occ({}), occ({ all_day: true, starts_at: "2026-12-01T00:00:00Z", ends_at: "2026-12-02T00:00:00Z" })],
      [task],
      "UTC",
    ).get("2026-12-01")!;
    expect(items.map((i) => i.kind + ":" + i.label)).toEqual(["event:All day", "event:09:00", "task:Due"]);
  });

  it("does not repeat an event that ends exactly at midnight", () => {
    const o = occ({ starts_at: "2026-12-01T22:00:00Z", ends_at: "2026-12-02T00:00:00Z" });
    expect(itemsByDay(days, [o], [], "UTC").get("2026-12-02")).toEqual([]);
  });
});

it("builds the range for whole local days", () => {
  expect(rangeFor(days, "Europe/Paris")).toEqual({
    start: "2026-11-29T23:00:00.000Z",
    end: "2026-12-03T23:00:00.000Z",
  });
});
