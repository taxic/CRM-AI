import { describe, expect, it } from "vitest";
import { FormError } from "./forms";
import { acceptLabel, cadenceText, personPayload, relativeDay } from "./intelligence";

describe("relativeDay", () => {
  const now = new Date("2030-03-04T23:30:00Z"); // Tue 00:30 in Madrid
  it("counts days in the viewer's zone", () => {
    expect(relativeDay("2030-03-04T23:10:00Z", now, "Europe/Madrid")).toBe("today");
    expect(relativeDay("2030-03-04T22:50:00Z", now, "Europe/Madrid")).toBe("yesterday");
    expect(relativeDay("2030-03-04T22:50:00Z", now, "UTC")).toBe("today");
    expect(relativeDay("2030-03-01T10:00:00Z", now, "UTC")).toBe("3 days ago");
    expect(relativeDay("2030-03-08T10:00:00Z", now, "UTC")).toBe("in 4 days");
    expect(relativeDay("2030-03-05T10:00:00Z", now, "UTC")).toBe("tomorrow");
  });
});

describe("cadenceText", () => {
  it("says where the rhythm comes from", () => {
    expect(cadenceText({ cadence_days: 14, cadence_source: "set" })).toBe("Every 14 days (you set this)");
    expect(cadenceText({ cadence_days: 10, cadence_source: "inferred" })).toBe(
      "About every 10 days (your usual rhythm)",
    );
    expect(cadenceText({ cadence_days: null, cadence_source: null })).toBe("No rhythm yet");
  });
});

describe("acceptLabel", () => {
  it("names what accepting creates", () => {
    expect(acceptLabel({ proposal: { task: {} } })).toBe("Make task");
    expect(acceptLabel({ proposal: { person: {} } })).toBe("Add person");
    expect(acceptLabel({ proposal: { commitment: {} } })).toBe("Track promise");
  });
});

describe("personPayload", () => {
  it("keeps only filled fields when adding", () => {
    expect(personPayload({ name: " Ana ", email: "", contact_every_days: "14" })).toEqual({
      name: "Ana",
      contact_every_days: 14,
    });
  });
  it("clears emptied fields when editing", () => {
    expect(personPayload({ name: "Ana", email: "", notes: "x" }, { editing: true })).toEqual({
      name: "Ana",
      email: null,
      phone: null,
      organization: null,
      job_title: null,
      notes: "x",
      contact_every_days: null,
    });
  });
  it("rejects a missing name or a bad rhythm", () => {
    expect(() => personPayload({ name: "" })).toThrow(FormError);
    expect(() => personPayload({ name: "Ana", contact_every_days: "0" })).toThrow("1 to 3650");
    expect(() => personPayload({ name: "Ana", contact_every_days: "2.5" })).toThrow(FormError);
  });
});
