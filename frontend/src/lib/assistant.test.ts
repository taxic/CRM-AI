import { describe, expect, it } from "vitest";
import { actionHref, chatEntries, type StoredMessage } from "./assistant";

function msg(seq: number, role: StoredMessage["role"], extra: Partial<StoredMessage> = {}): StoredMessage {
  return {
    id: `m${seq}`,
    seq,
    role,
    content: "",
    tool_calls: [],
    tool_name: null,
    model: null,
    mode: null,
    created_at: "2026-11-29T10:00:00Z",
    ...extra,
  };
}

describe("chatEntries", () => {
  it("attaches tool actions to the answer that follows them", () => {
    const entries = chatEntries([
      msg(3, "tool", {
        tool_name: "create_task",
        tool_calls: [
          { tool: "create_task", ok: true, summary: "Created task 'X'", entity_type: "task", entity_id: "t1" },
        ],
      }),
      msg(0, "user", { content: "add X" }),
      msg(1, "assistant", { tool_calls: [{ name: "create_task", arguments: {} }] }),
      msg(4, "assistant", { content: "Added X.", mode: "tools" }),
      msg(5, "user", { content: "thanks" }),
      msg(6, "assistant", { content: "Any time." }),
    ]);
    expect(entries.map((e) => [e.role, e.text])).toEqual([
      ["user", "add X"],
      ["assistant", "Added X."],
      ["user", "thanks"],
      ["assistant", "Any time."],
    ]);
    expect(entries[1].actions).toHaveLength(1);
    expect(entries[1].actions[0]).toMatchObject({ ok: true, summary: "Created task 'X'", entity_id: "t1" });
    expect(entries[1].mode).toBe("tools");
    expect(entries[3].actions).toEqual([]);
  });

  it("keeps what was recalled for each answer", () => {
    const recalled = [{ entity_type: "memory", id: "m1", title: "Matt prefers mornings" }];
    const [user, answer] = chatEntries([msg(0, "user"), msg(1, "assistant", { content: "ok", recalled })]);
    expect(user.recalled).toEqual([]);
    expect(answer.recalled).toEqual(recalled);
    // Messages stored before Phase 5 have no recalled field.
    const [, old] = chatEntries([msg(0, "user"), msg(1, "assistant", { content: "ok" })]);
    expect(old.recalled).toEqual([]);
  });

  it("copes with a tool message that has no recorded outcome", () => {
    const [, answer] = chatEntries([msg(0, "user"), msg(1, "tool", { tool_name: "search_tasks" }), msg(2, "assistant")]);
    expect(answer.actions[0]).toMatchObject({ tool: "search_tasks", ok: false });
  });
});

describe("actionHref", () => {
  const base = { tool: "t", arguments: {}, ok: true, summary: "" };
  it("links tasks and events", () => {
    expect(actionHref({ ...base, entity_type: "task", entity_id: "a" })).toBe("/tasks/a");
    expect(actionHref({ ...base, entity_type: "event", entity_id: "b" })).toBe("/calendar/events/b");
    expect(actionHref({ ...base, entity_type: "memory", entity_id: "c" })).toBe("/memory/c");
    expect(actionHref({ ...base, entity_type: null, entity_id: null })).toBeNull();
  });
});
