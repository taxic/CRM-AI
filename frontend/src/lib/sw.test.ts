import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const source = readFileSync(path.resolve(__dirname, "../../public/sw.js"), "utf8");

type FetchEvent = { request: object; respondWith: (r: Promise<Response>) => void };

/** Runs public/sw.js with stand-ins for the browser's worker globals. */
function load(fetchImpl: (req: object, init: { signal: AbortSignal }) => Promise<Response>) {
  const handlers: Record<string, (e: FetchEvent) => void> = {};
  const self = { addEventListener: (type: string, fn: never) => (handlers[type] = fn) };
  const caches = { match: async () => new Response("offline page") };
  new Function("self", "caches", "fetch", source)(self, caches, fetchImpl);
  /** The worker's answer, or null when it leaves the request to the browser. */
  return (url: string, init: { mode?: string; method?: string } = {}) => {
    let answer: Promise<Response> | null = null;
    handlers.fetch({
      request: { url: `https://home.example${url}`, mode: "navigate", method: "GET", ...init },
      respondWith: (r) => (answer = r),
    });
    return answer as Promise<Response> | null;
  };
}

const text = async (r: Promise<Response> | null) => (await r!).text();

describe("service worker", () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => void vi.useRealTimers());

  it("passes pages through, including the app's own errors", async () => {
    expect(await text(load(async () => new Response("page"))("/today"))).toBe("page");
    const broken = load(async () => new Response("app error", { status: 500 }));
    expect(await text(broken("/today"))).toBe("app error");
  });

  it("shows the offline page when there is no connection or the proxy finds no app", async () => {
    expect(await text(load(async () => Promise.reject(new TypeError()))("/today"))).toBe(
      "offline page",
    );
    const down = load(async () => new Response("bad gateway", { status: 502 }));
    expect(await text(down("/today"))).toBe("offline page");
  });

  it("stops waiting for a server that never answers", async () => {
    const silent = load(
      (_req, { signal }) =>
        new Promise((_ok, fail) => signal.addEventListener("abort", () => fail(signal.reason))),
    );
    const answer = silent("/today");
    await vi.advanceTimersByTimeAsync(20_000);
    expect(await text(answer)).toBe("offline page");
  });

  it("leaves everything but page loads alone", () => {
    const fetchImpl = vi.fn();
    const send = load(fetchImpl);
    expect(send("/today", { mode: "cors" })).toBeNull();
    expect(send("/tasks", { method: "POST" })).toBeNull();
    expect(send("/integrations/google/callback?code=x")).toBeNull();
    expect(fetchImpl).not.toHaveBeenCalled();
  });
});
