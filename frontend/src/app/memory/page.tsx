import Link from "next/link";
import { AddMemoryForm } from "@/components/MemoryForms";
import { formatInstant } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";
import {
  getIndexStatus,
  KIND_LABELS,
  listMemories,
  parseKind,
  recordHref,
  searchAll,
  TYPE_LABELS,
  type IndexStatus,
  type Memory,
  type MemoryKind,
  type SearchResponse,
} from "@/lib/memory";
import { runReindex, setMemoryStatus } from "./actions";

export const dynamic = "force-dynamic";

type Params = { q?: string; kind?: string; view?: string; reindexed?: string; reindex_error?: string };

export default async function MemoryPage({ searchParams }: { searchParams: Promise<Params> }) {
  const params = await searchParams;
  const q = params.q?.trim() || undefined;
  const kind = parseKind(params.kind);
  const forgotten = params.view === "forgotten";
  const tz = await viewerTimeZone();

  const [memoriesRes, statusRes, searchRes] = await Promise.all([
    listMemories({ kind, status: forgotten ? "archived" : "active" }),
    getIndexStatus(),
    q ? searchAll(q) : Promise.resolve(null),
  ]);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Memory</h1>
          <p className="muted">
            What the assistant knows about you and your world. It reads these before every answer.
          </p>
        </div>
        <form className="search" role="search" action="/memory">
          <input name="q" defaultValue={q} placeholder="Search everything" aria-label="Search everything" />
        </form>
      </div>

      {searchRes ? <SearchResults q={q!} res={searchRes} /> : null}

      <IndexCard status={statusRes} reindexed={params.reindexed === "1"} reindexError={params.reindex_error} />

      <section className="card">
        <AddMemoryForm />
      </section>

      <div className="tabs" role="tablist">
        <Tab href="/memory" active={!kind && !forgotten}>
          All
        </Tab>
        {(Object.keys(KIND_LABELS) as MemoryKind[]).map((k) => (
          <Tab key={k} href={`/memory?kind=${k}`} active={kind === k && !forgotten}>
            {KIND_LABELS[k]}s
          </Tab>
        ))}
        <Tab href="/memory?view=forgotten" active={forgotten}>
          Forgotten
        </Tab>
      </div>

      <section className="card">
        {!memoriesRes.ok ? (
          <p className="error">{memoriesRes.error}</p>
        ) : memoriesRes.data.items.length === 0 ? (
          <p className="muted">
            {forgotten
              ? "Nothing forgotten."
              : "No memories yet. Add one above, or tell the assistant something worth remembering."}
          </p>
        ) : (
          <ul className="memory-list">
            {memoriesRes.data.items.map((m) => (
              <MemoryRow key={m.id} memory={m} tz={tz} />
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

function Tab({ href, active, children }: { href: string; active: boolean; children: React.ReactNode }) {
  return (
    <Link href={href} className={active ? "tab active" : "tab"} aria-current={active ? "page" : undefined}>
      {children}
    </Link>
  );
}

function MemoryRow({ memory, tz }: { memory: Memory; tz: string }) {
  const archived = memory.status === "archived";
  return (
    <li className="memory-row" data-testid="memory">
      <span className={`badge badge-kind-${memory.kind}`}>{KIND_LABELS[memory.kind]}</span>
      <div className="memory-main">
        <Link href={`/memory/${memory.id}`} className="memory-content">
          {memory.content}
        </Link>
        <div className="task-meta">
          {memory.origin === "assistant" ? "Saved by the assistant" : "Added by you"} ·{" "}
          {formatInstant(memory.updated_at, tz, { dateStyle: "medium" })}
          {memory.last_recalled_at
            ? ` · last used ${formatInstant(memory.last_recalled_at, tz, { dateStyle: "medium" })}`
            : ""}
        </div>
      </div>
      <form action={setMemoryStatus}>
        <input type="hidden" name="id" value={memory.id} />
        <input type="hidden" name="status" value={archived ? "active" : "archived"} />
        <button className="button small">{archived ? "Restore" : "Forget"}</button>
      </form>
    </li>
  );
}

function SearchResults({ q, res }: { q: string; res: Awaited<ReturnType<typeof searchAll>> }) {
  if (!res.ok) {
    return (
      <section className="card">
        <p className="error">{res.error}</p>
      </section>
    );
  }
  const data: SearchResponse = res.data;
  return (
    <section className="card" aria-label="Search results">
      <div className="card-head">
        <h2>
          Results for “{q}” <span className="muted small">{data.hits.length}</span>
        </h2>
        <Link href="/memory" className="small">
          Clear
        </Link>
      </div>
      {data.notice ? <p className="muted small">{data.notice}</p> : null}
      {data.hits.length === 0 ? (
        <p className="muted">Nothing found.</p>
      ) : (
        <ul className="search-hits">
          {data.hits.map((h) => {
            const href = recordHref(h.entity_type, h.id);
            return (
              <li key={`${h.entity_type}:${h.id}`} className="search-hit">
                <span className="badge badge-muted">{TYPE_LABELS[h.entity_type]}</span>
                <div>
                  {href ? <Link href={href}>{h.title}</Link> : <strong>{h.title}</strong>}
                  <div className="task-meta">{h.snippet}</div>
                  <div className="task-meta">
                    {h.matched_by.includes("semantic") ? "Similar meaning" : null}
                    {h.matched_by.length === 2 ? " · " : null}
                    {h.matched_by.includes("keyword") ? "Matching words" : null}
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function IndexCard({
  status,
  reindexed,
  reindexError,
}: {
  status: Awaited<ReturnType<typeof getIndexStatus>>;
  reindexed: boolean;
  reindexError?: string;
}) {
  if (!status.ok) {
    return (
      <section className="card">
        <p className="error">{status.error}</p>
      </section>
    );
  }
  const s: IndexStatus = status.data;
  const records = s.types.reduce((n, t) => n + t.records, 0);
  const indexed = s.types.reduce((n, t) => n + Math.min(t.indexed, t.records), 0);
  return (
    <section className={`card model-banner${s.available ? "" : " warn"}`} aria-label="Search index">
      <div>
        {s.available ? (
          <>
            <strong>Search by meaning is on</strong> <span className="badge badge-muted">{s.embedding_model}</span>
            <p className="small muted">
              {indexed} of {records} records indexed
              {s.pending ? `, ${s.pending} waiting (they are indexed as you search, or now with Reindex)` : ""}.
            </p>
          </>
        ) : (
          <>
            <strong>Keyword search only.</strong>
            <p className="small muted">
              {s.notice} To search by meaning, install an embedding model (for example{" "}
              <code>ollama pull nomic-embed-text</code>), set <code>MODEL_EMBEDDING</code> and restart the backend.
            </p>
          </>
        )}
        {reindexed ? <p className="small">Index is up to date.</p> : null}
        {reindexError ? <p className="error small">{reindexError}</p> : null}
      </div>
      {s.available ? (
        <form action={runReindex}>
          <button className="button small">Reindex</button>
        </form>
      ) : null}
    </section>
  );
}
