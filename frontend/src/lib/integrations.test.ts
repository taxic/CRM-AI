import { describe, expect, it } from "vitest";
import { FormError } from "./forms";
import { mcpPayload, parseEnv, parseHeaders, selectedCalendars, toolChoices } from "./integrations";

describe("parseHeaders / parseEnv", () => {
  it("reads one header per line and keeps colons in values", () => {
    expect(parseHeaders("Authorization: Bearer a:b\n\n X-Api-Key:k ")).toEqual({
      Authorization: "Bearer a:b",
      "X-Api-Key": "k",
    });
  });
  it("rejects lines that are not headers", () => {
    expect(() => parseHeaders("Bearer token")).toThrow(FormError);
  });
  it("reads NAME=value lines", () => {
    expect(parseEnv("API_KEY=x=y\r\nDEBUG=")).toEqual({ API_KEY: "x=y", DEBUG: "" });
    expect(() => parseEnv("1BAD=x")).toThrow(FormError);
  });
});

describe("mcpPayload", () => {
  it("builds an HTTP server", () => {
    expect(
      mcpPayload({ name: " Home ", transport: "http", url: "http://host.docker.internal:8808/mcp", headers: "" }),
    ).toEqual({ name: "Home", transport: "http", url: "http://host.docker.internal:8808/mcp", headers: {} });
  });
  it("builds a command server with one argument per line", () => {
    expect(mcpPayload({ name: "Files", transport: "stdio", command: "python", args: "-m\nserver --flag" })).toEqual({
      name: "Files",
      transport: "stdio",
      command: "python",
      args: ["-m", "server --flag"],
      env: {},
    });
  });
  it("needs a usable URL", () => {
    expect(() => mcpPayload({ name: "x", transport: "http", url: "localhost:8808" })).toThrow(/http:\/\//);
  });
});

describe("form choices", () => {
  it("reads tool switches and permissions", () => {
    expect(toolChoices({ on_add: "on", perm_add: "read", perm_note: "write" }, ["add", "note"])).toEqual([
      { name: "add", enabled: true, permission: "read" },
      { name: "note", enabled: false, permission: "write" },
    ]);
  });
  it("maps ticked calendars to their ids", () => {
    const cals = [
      { id: "primary", name: "Me", primary: true, timezone: "UTC", selected: true },
      { id: "w@group", name: "Work", primary: false, timezone: "UTC", selected: false },
    ];
    expect(selectedCalendars({ cal_1: "on" }, cals)).toEqual(["w@group"]);
  });
});
