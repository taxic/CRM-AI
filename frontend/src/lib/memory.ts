/**
 * Memories and search: types, backend calls and small pure helpers.
 * Server-side only, like the rest of src/lib.
 */

import { request, type Page } from "./backend";
import { FormError, type Fields } from "./forms";

export type MemoryKind = "fact" | "preference" | "instruction";
export type MemoryStatus = "active" | "archived";
export type EntityType = "person" | "project" | "task" | "event" | "commitment" | "interaction" | "memory";

export interface Memory {
  id: string;
  content: string;
  kind: MemoryKind;
  status: MemoryStatus;
  person_id: string | null;
  project_id: string | null;
  last_recalled_at: string | null;
  source_id: string | null;
  origin: string;
  created_at: string;
  updated_at: string;
}

export interface Source {
  id: string;
  kind: string;
  title: string | null;
  uri: string | null;
  excerpt: string | null;
  captured_at: string;
}

export interface SearchHit {
  entity_type: EntityType;
  id: string;
  title: string;
  snippet: string;
  score: number;
  similarity: number | null;
  matched_by: ("semantic" | "keyword")[];
}

export interface SearchResponse {
  query: string;
  mode: "hybrid" | "keyword";
  embedding_model: string | null;
  notice: string | null;
  hits: SearchHit[];
}

export interface IndexStatus {
  embedding_model: string | null;
  available: boolean;
  notice: string | null;
  pending: number;
  types: { entity_type: EntityType; records: number; indexed: number }[];
}

export interface ReindexResult {
  embedding_model: string;
  embedded: number;
  unchanged: number;
  pending: number;
}

export const KIND_LABELS: Record<MemoryKind, string> = {
  fact: "Fact",
  preference: "Preference",
  instruction: "Instruction",
};

export const KIND_HELP: Record<MemoryKind, string> = {
  fact: "Something true about your world",
  preference: "How you like things done",
  instruction: "How the assistant should behave",
};

export const TYPE_LABELS: Record<EntityType, string> = {
  person: "Person",
  project: "Project",
  task: "Task",
  event: "Event",
  commitment: "Commitment",
  interaction: "Interaction",
  memory: "Memory",
};

/** Where a record can be opened in the UI, if it has a page. */
export function recordHref(type: string | null, id: string | null): string | null {
  if (!id) return null;
  if (type === "task") return `/tasks/${id}`;
  if (type === "event") return `/calendar/events/${id}`;
  if (type === "memory") return `/memory/${id}`;
  if (type === "person") return `/people/${id}`;
  return null;
}

/** Only links inside this app are followed from a source's uri. */
export function sourceHref(source: Pick<Source, "uri">): string | null {
  const uri = source.uri ?? "";
  return uri.startsWith("/") && !uri.startsWith("//") ? uri : null;
}

const KINDS = Object.keys(KIND_LABELS) as MemoryKind[];

export function parseKind(value: string | undefined): MemoryKind | undefined {
  return KINDS.includes(value as MemoryKind) ? (value as MemoryKind) : undefined;
}

/** Form fields → body for POST/PATCH /api/memories. */
export function memoryPayload(fields: Fields): { content: string; kind: MemoryKind; status?: MemoryStatus } {
  const content = (fields.content ?? "").trim();
  if (!content) throw new FormError("Write what to remember");
  if (content.length > 2000) throw new FormError("Keep a memory under 2000 characters");
  const kind = parseKind(fields.kind) ?? "fact";
  const status = fields.status === "archived" || fields.status === "active" ? fields.status : undefined;
  return status ? { content, kind, status } : { content, kind };
}

export const listMemories = (query: Record<string, string | undefined>) =>
  request<Page<Memory>>("/api/memories", { query: { limit: "200", ...query } });
export const getMemory = (id: string) => request<Memory>(`/api/memories/${encodeURIComponent(id)}`);
export const getSource = (id: string) => request<Source>(`/api/sources/${encodeURIComponent(id)}`);
/** Search may embed new records first, and the model can be slow on a CPU. */
export const searchAll = (q: string) =>
  request<SearchResponse>("/api/search", { query: { q, limit: "20" }, timeoutMs: 120_000 });
export const getIndexStatus = () => request<IndexStatus>("/api/search/status", { timeoutMs: 30_000 });
export const reindex = () =>
  request<ReindexResult>("/api/search/reindex", { method: "POST", timeoutMs: 30 * 60_000 });
