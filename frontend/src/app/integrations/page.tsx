import Link from "next/link";
import {
  integrationsInfo,
  listIntegrations,
  STATUS_BADGES,
  STATUS_LABELS,
  type Integration,
} from "@/lib/integrations";
import { formatInstant } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";
import { addMcpServer, connectGoogle, pasteGoogleAddress, syncNow, toggleIntegration } from "./actions";
import { McpTransportFields } from "@/components/McpTransportFields";

export const dynamic = "force-dynamic";

interface Flags {
  error?: string;
  removed?: string;
  queued?: string;
}

export default async function IntegrationsPage({ searchParams }: { searchParams: Promise<Flags> }) {
  const flags = await searchParams;
  const tz = await viewerTimeZone();
  const [listRes, infoRes] = await Promise.all([listIntegrations(), integrationsInfo()]);
  const info = infoRes.ok ? infoRes.data : null;
  const items = listRes.ok ? listRes.data : [];
  const waiting = items.some((i) => i.kind === "google" && i.status === "pending");

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Integrations</h1>
          <p className="muted">
            Connect outside services. Google brings in your calendar and lets the assistant read your email; MCP servers
            give the assistant extra tools.
          </p>
        </div>
      </div>

      {flags.error ? (
        <p className="card error" role="alert">
          {flags.error}
        </p>
      ) : null}
      {flags.removed ? (
        <p className="card small" role="status">
          Removed.
        </p>
      ) : null}
      {flags.queued ? (
        <p className="card small" role="status">
          Sync queued. The worker picks it up within a minute.
        </p>
      ) : null}
      {info && !info.secret_key_set ? (
        <p className="card small" role="alert">
          <strong>INTEGRATION_SECRET_KEY is not set.</strong> Integrations store passwords and tokens encrypted with it.
          Add a long random string to <code>.env</code> and restart (see the README, &ldquo;Integrations&rdquo;).
        </p>
      ) : null}

      <section className="card">
        {!listRes.ok ? (
          <p className="error">{listRes.error}</p>
        ) : items.length === 0 ? (
          <p className="muted">Nothing connected yet.</p>
        ) : (
          <ul className="inbox-list">
            {items.map((i) => (
              <IntegrationRow key={i.id} i={i} tz={tz} />
            ))}
          </ul>
        )}
      </section>

      <section className="card" aria-labelledby="google-head">
        <h2 id="google-head">Connect Google</h2>
        {info && !info.google_configured ? (
          <p className="small">
            Google is not set up yet: create an OAuth client in Google Cloud and put <code>GOOGLE_CLIENT_ID</code> and{" "}
            <code>GOOGLE_CLIENT_SECRET</code> in <code>.env</code> (README, &ldquo;Connecting Google&rdquo;). Its
            authorised redirect URI must be <code>{info.google_redirect_uri}</code>.
          </p>
        ) : (
          <form action={connectGoogle} className="form" aria-label="Connect Google">
            <p className="small muted">
              Read-only access. Calendar events are imported every {info?.sync_minutes ?? 15} minutes; emails with people
              already in your contacts are recorded, and the assistant can search your mail when you ask.
            </p>
            <label className="checkbox">
              <input type="checkbox" name="calendar" defaultChecked /> Calendar (import events)
            </label>
            <label className="checkbox">
              <input type="checkbox" name="gmail" defaultChecked /> Gmail (read-only)
            </label>
            <div className="form-actions">
              <button className="button primary">Sign in with Google</button>
            </div>
          </form>
        )}
        {waiting || flags.error ? (
          <form action={pasteGoogleAddress} className="form" aria-label="Paste Google address">
            <p className="small muted">
              Did Google send you to a page that would not load (for example because this app runs on another
              computer)? Copy the whole address from the browser&apos;s address bar and paste it here.
            </p>
            <label>
              Address Google sent you to
              <input name="url" required placeholder={`${info?.google_redirect_uri ?? ""}?state=…&code=…`} />
            </label>
            <div className="form-actions">
              <button className="button">Finish sign-in</button>
            </div>
          </form>
        ) : null}
      </section>

      <section className="card" aria-labelledby="mcp-head">
        <h2 id="mcp-head">Add an MCP server</h2>
        <p className="small muted">
          The app lists the server&apos;s tools; all of them start switched off. You then choose which ones the assistant
          may use, and whether each one only reads (runs right away) or changes things (follows your approval setting).
        </p>
        <form action={addMcpServer} className="form" aria-label="Add MCP server">
          <label>
            Name
            <input name="name" required maxLength={200} placeholder="Home Assistant" />
          </label>
          <McpTransportFields allowStdio={info?.mcp_allow_stdio ?? false} />
          <div className="form-actions">
            <button className="button primary">Add server</button>
          </div>
        </form>
      </section>
    </>
  );
}

function IntegrationRow({ i, tz }: { i: Integration; tz: string }) {
  const when = (iso: string) => formatInstant(iso, tz, { dateStyle: "medium", timeStyle: "short" });
  const detail =
    i.kind === "google"
      ? [i.calendar ? "Calendar" : null, i.gmail ? "Gmail" : null].filter(Boolean).join(" + ") || "Nothing selected"
      : `${i.tools.filter((t) => t.enabled).length} of ${i.tools.length} tools on · ${i.transport === "stdio" ? i.command : i.url}`;
  return (
    <li className={`inbox-row${i.enabled ? "" : " disabled"}`} data-testid="integration">
      <span className={`badge ${i.enabled ? STATUS_BADGES[i.status] : "badge-muted"}`}>
        {i.enabled ? STATUS_LABELS[i.status] : "Off"}
      </span>
      <div className="inbox-main">
        <Link href={`/integrations/${i.id}`} className="inbox-title">
          {i.name}
        </Link>
        <div className="task-meta">
          {i.kind === "google" ? "Google" : "MCP server"} · {detail}
        </div>
        {i.kind === "google" && i.last_sync_at ? (
          <div className="task-meta">Last sync {when(i.last_sync_at)}</div>
        ) : null}
        {i.last_error ? <div className="error small">{i.last_error}</div> : null}
      </div>
      <div className="row-actions">
        {i.kind === "google" && i.enabled && (i.status === "connected" || i.status === "error") ? (
          <form action={syncNow}>
            <input type="hidden" name="id" value={i.id} />
            <button className="button small">Sync now</button>
          </form>
        ) : null}
        {i.kind === "google" && (i.status === "needs_auth" || i.status === "pending") ? (
          <form action={connectGoogle}>
            <input type="hidden" name="id" value={i.id} />
            {i.calendar || i.status === "pending" ? <input type="hidden" name="calendar" value="on" /> : null}
            {i.gmail || i.status === "pending" ? <input type="hidden" name="gmail" value="on" /> : null}
            <button className="button small">Sign in again</button>
          </form>
        ) : null}
        <form action={toggleIntegration}>
          <input type="hidden" name="id" value={i.id} />
          <input type="hidden" name="enabled" value={i.enabled ? "false" : "true"} />
          <button className="button small">{i.enabled ? "Turn off" : "Turn on"}</button>
        </form>
      </div>
    </li>
  );
}
