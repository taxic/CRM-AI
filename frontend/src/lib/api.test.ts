import { describe, expect, it } from "vitest";
import { fetchSystemStatus, formatBytes, roleLabel } from "./api";

describe("fetchSystemStatus", () => {
  it("returns data on success", async () => {
    const fake = (async () =>
      new Response(JSON.stringify({ status: "ok" }), { status: 200 })) as typeof fetch;
    const result = await fetchSystemStatus(fake, "http://b");
    expect(result.ok).toBe(true);
  });

  it("reports HTTP errors without throwing", async () => {
    const fake = (async () => new Response("nope", { status: 500 })) as typeof fetch;
    const result = await fetchSystemStatus(fake, "http://b");
    expect(result).toEqual({ ok: false, error: "Backend returned HTTP 500", backendUrl: "http://b" });
  });

  it("reports network errors without throwing", async () => {
    const fake = (async () => {
      throw new TypeError("fetch failed");
    }) as typeof fetch;
    const result = await fetchSystemStatus(fake, "http://b");
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.error).toContain("fetch failed");
  });
});

describe("helpers", () => {
  it("formats bytes", () => {
    expect(formatBytes(null)).toBe("");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2_000_000_000)).toBe("1.9 GB");
  });
  it("labels roles", () => {
    expect(roleLabel("not_installed")).toBe("Not installed");
  });
});
