import { describe, expect, it } from "vitest";
import { FormError } from "./forms";
import { memoryPayload, parseKind, recordHref, sourceHref } from "./memory";

describe("memoryPayload", () => {
  it("trims content and defaults the kind", () => {
    expect(memoryPayload({ content: "  Ana prefers calls  " })).toEqual({ content: "Ana prefers calls", kind: "fact" });
  });

  it("keeps a valid kind and status, ignores unknown ones", () => {
    expect(memoryPayload({ content: "x", kind: "instruction", status: "archived" })).toEqual({
      content: "x",
      kind: "instruction",
      status: "archived",
    });
    expect(memoryPayload({ content: "x", kind: "secret", status: "deleted" })).toEqual({ content: "x", kind: "fact" });
  });

  it("rejects empty or very long content", () => {
    expect(() => memoryPayload({ content: "   " })).toThrow(FormError);
    expect(() => memoryPayload({ content: "a".repeat(2001) })).toThrow(FormError);
  });
});

describe("links", () => {
  it("links records that have pages", () => {
    expect(recordHref("memory", "m")).toBe("/memory/m");
    expect(recordHref("task", "t")).toBe("/tasks/t");
    expect(recordHref("person", "p")).toBe("/people/p");
    expect(recordHref("project", "p")).toBeNull();
    expect(recordHref("task", null)).toBeNull();
  });

  it("only follows in-app source links", () => {
    expect(sourceHref({ uri: "/assistant?c=1" })).toBe("/assistant?c=1");
    expect(sourceHref({ uri: "//evil.example" })).toBeNull();
    expect(sourceHref({ uri: "https://example.com" })).toBeNull();
    expect(sourceHref({ uri: null })).toBeNull();
  });

  it("parses kinds", () => {
    expect(parseKind("preference")).toBe("preference");
    expect(parseKind("nope")).toBeUndefined();
    expect(parseKind(undefined)).toBeUndefined();
  });
});
