import { describe, expect, it } from "vitest";
import { backLabel, isActive, NAV_GROUPS, TAB_BAR } from "./nav";

describe("isActive", () => {
  it("matches a section and its sub-pages", () => {
    expect(isActive("/tasks", "/tasks")).toBe(true);
    expect(isActive("/tasks", "/tasks/abc")).toBe(true);
  });
  it("does not match a different section with the same prefix", () => {
    expect(isActive("/tasks", "/tasksets")).toBe(false);
  });
  it("only matches the root for system status", () => {
    expect(isActive("/", "/")).toBe(true);
    expect(isActive("/", "/today")).toBe(false);
  });
});

describe("backLabel", () => {
  it("names the section for a section's main page", () => {
    expect(backLabel("/today")).toBe("Today");
    expect(backLabel("/calendar?view=week&date=2026-12-01")).toBe("Calendar");
    expect(backLabel("/")).toBe("System status");
  });
  it("falls back to Back for deeper pages", () => {
    expect(backLabel("/people/123")).toBe("Back");
  });
});

describe("navigation", () => {
  it("lists every section once", () => {
    const hrefs = NAV_GROUPS.flatMap((g) => g.links.map((l) => l.href));
    expect(new Set(hrefs).size).toBe(hrefs.length);
    expect(hrefs).toHaveLength(10);
    for (const t of TAB_BAR) expect(hrefs).toContain(t);
  });
});
