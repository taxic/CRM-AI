/**
 * Types and calls for the backend's assistant API, plus helpers to turn a
 * stored conversation into what the chat page shows. Server-side only.
 */

import { request } from "./backend";
import { recordHref } from "./memory";

export type AgentMode = "tools" | "json" | "chat_only";

export interface ProbeResult {
  passed: boolean;
  detail: string;
  latency_ms: number | null;
}

export interface CapabilityReport {
  model: string;
  tool_calling: ProbeResult;
  structured_output: ProbeResult;
  recommended_mode: AgentMode;
  tested_at: string;
}

export interface AssistantStatus {
  model: string | null;
  mode_setting: "auto" | AgentMode;
  mode: AgentMode | null;
  capabilities: CapabilityReport | null;
  allow_writes: boolean;
  auto_memory: boolean;
  tools: { name: string; description: string; permission: "read" | "write" }[];
}

export interface AgentAction {
  tool: string;
  arguments: Record<string, unknown>;
  ok: boolean;
  summary: string;
  entity_type: string | null;
  entity_id: string | null;
  /** Set when the change was held for approval instead of being made. */
  approval_id?: string | null;
}

export interface RecalledItem {
  entity_type: string;
  id: string;
  title: string;
}

export interface AgentReply {
  conversation_id: string;
  reply: string;
  mode: AgentMode;
  model: string;
  actions: AgentAction[];
  recalled: RecalledItem[];
  steps: number;
  finished: boolean;
  /** Paused until its proposed changes are decided; it continues afterwards. */
  waiting_for_approval?: boolean;
  run_id?: string | null;
  error: string | null;
}

export interface Conversation {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface StoredMessage {
  id: string;
  seq: number;
  role: "user" | "assistant" | "tool";
  content: string;
  tool_calls: Record<string, unknown>[];
  tool_name: string | null;
  recalled?: RecalledItem[];
  model: string | null;
  mode: string | null;
  created_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: StoredMessage[];
}

export const MODE_LABELS: Record<AgentMode, string> = {
  tools: "Tool calling",
  json: "JSON actions",
  chat_only: "Answers only",
};

export const MODE_HELP: Record<AgentMode, string> = {
  tools:
    "The model passed the tool-calling test: it can look things up, create or update tasks, and remember things.",
  json: "Native tool calling did not pass, so actions use structured JSON replies instead. Works, but can be less reliable.",
  chat_only:
    "This model passed neither capability test. It answers from a snapshot of your data but cannot look things up or make changes.",
};

/** Model calls can be slow on a CPU-only server; the backend has its own timeout. */
const CHAT_TIMEOUT_MS = 10 * 60_000;

export const getAssistantStatus = () => request<AssistantStatus>("/api/assistant/status");
export const testCapabilities = () =>
  request<AssistantStatus>("/api/assistant/capabilities/test", {
    method: "POST",
    timeoutMs: CHAT_TIMEOUT_MS,
  });
export const listConversations = () =>
  request<{ items: Conversation[]; total: number }>("/api/assistant/conversations", {
    query: { limit: "30" },
  });
export const getConversation = (id: string) =>
  request<ConversationDetail>(`/api/assistant/conversations/${encodeURIComponent(id)}`);
export const sendChat = (body: { message: string; conversation_id?: string; timezone: string }) =>
  request<AgentReply>("/api/assistant/chat", { method: "POST", body, timeoutMs: CHAT_TIMEOUT_MS });
export const deleteConversation = (id: string) =>
  request<void>(`/api/assistant/conversations/${encodeURIComponent(id)}`, { method: "DELETE" });

export interface ChatEntry {
  id: string;
  role: "user" | "assistant";
  text: string;
  actions: AgentAction[];
  recalled: RecalledItem[];
  mode: string | null;
}

function asAction(raw: Record<string, unknown> | undefined, toolName: string | null): AgentAction {
  return {
    tool: String(raw?.tool ?? toolName ?? "tool"),
    arguments: (raw?.arguments as Record<string, unknown>) ?? {},
    ok: raw?.ok === true,
    summary: String(raw?.summary ?? toolName ?? ""),
    entity_type: (raw?.entity_type as string | null) ?? null,
    entity_id: (raw?.entity_id as string | null) ?? null,
    approval_id: (raw?.approval_id as string | null) ?? null,
  };
}

/**
 * What the chat shows: user messages, and each assistant answer with the
 * tool actions that led to it. The raw tool traffic stays in the API.
 */
export function chatEntries(messages: StoredMessage[]): ChatEntry[] {
  const entries: ChatEntry[] = [];
  let pending: AgentAction[] = [];
  for (const m of [...messages].sort((a, b) => a.seq - b.seq)) {
    if (m.role === "user") {
      pending = [];
      entries.push({ id: m.id, role: "user", text: m.content, actions: [], recalled: [], mode: null });
    } else if (m.role === "tool") {
      pending.push(asAction(m.tool_calls[0], m.tool_name));
    } else if (m.tool_calls.length === 0) {
      entries.push({
        id: m.id,
        role: "assistant",
        text: m.content,
        actions: pending,
        recalled: m.recalled ?? [],
        mode: m.mode,
      });
      pending = [];
    }
  }
  return entries;
}

/** Where an action's record can be opened in the UI, if anywhere. */
export function actionHref(action: AgentAction): string | null {
  if (action.approval_id) return "/inbox";
  return recordHref(action.entity_type, action.entity_id);
}
