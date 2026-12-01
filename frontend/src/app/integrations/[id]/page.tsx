import Link from "next/link";
import { JOB_STATUS_LABELS } from "@/lib/automation";
import {
  getIntegration,
  integrationRuns,
  STATUS_BADGES,
  STATUS_LABELS,
  type Integration,
} from "@/lib/integrations";
import { formatInstant } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";
import {
  connectGoogle,
  refreshTools,
  removeIntegration,
  saveGoogle,
  saveMcp,
  saveMcpConnection,
  syncNow,
  toggleIntegration,
} from "../actions";

export const dynamic = "force-dynamic";

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

interface Flags {
  error?: string;
  saved?: string;
  queued?: string;
  connected?: string;
  added?: string;
  refreshed?: string;
}

const NOTICES: [keyof Flags, string][] = [
  ["connected", "Connected. The first sync starts within a minute."],
  ["added", "Server added. Switch on the tools the assistant may use."],
  ["saved", "Saved."],
  ["queued", "Sync queued. The worker picks it up within a minute."],
  ["refreshed", "Tool list refreshed."],
];

export default async function IntegrationPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<Flags>;
}) {
  const { id } = await params;
  const flags = await searchParams;
  const tz = await viewerTimeZone();
  const [res, runsRes] = await Promise.all([getIntegration(id), integrationRuns(id)]);
  if (!res.ok) {
    return (
      <section className="card">
        <p className="error">{res.status === 404 ? "This integration no longer exists." : res.error}</p>
        <Link href="/integrations">Back</Link>
      </section>
    );
  }
  const i = res.data;
  const when = (iso: string) => formatInstant(iso, tz, { dateStyle: "medium", timeStyle: "short" });

  return (
    <>
      <div className="page-head">
        <div>
          <Link href="/integrations" className="small">
            ← Integrations
          </Link>
          <h1>{i.name}</h1>
          <p className="muted small">
            <span className={`badge ${i.enabled ? STATUS_BADGES[i.status] : "badge-muted"}`}>
              {i.enabled ? STATUS_LABELS[i.status] : "Off"}
            </span>{" "}
            {i.kind === "google"
              ? i.last_sync_at
                ? `Last sync ${when(i.last_sync_at)}`
                : "Not synced yet"
              : i.last_sync_at
                ? `Tools listed ${when(i.last_sync_at)}`
                : null}
          </p>
        </div>
        <div className="page-actions">
          {i.kind === "google" && i.enabled && (i.status === "connected" || i.status === "error") ? (
            <form action={syncNow}>
              <input type="hidden" name="id" value={i.id} />
              <input type="hidden" name="return_to" value="detail" />
              <button className="button">Sync now</button>
            </form>
          ) : null}
          <form action={toggleIntegration}>
            <input type="hidden" name="id" value={i.id} />
            <input type="hidden" name="return_to" value="detail" />
            <input type="hidden" name="enabled" value={i.enabled ? "false" : "true"} />
            <button className="button">{i.enabled ? "Turn off" : "Turn on"}</button>
          </form>
        </div>
      </div>

      {flags.error ? (
        <p className="card error" role="alert">
          {flags.error}
        </p>
      ) : null}
      {NOTICES.filter(([k]) => flags[k]).map(([k, text]) => (
        <p key={k} className="card small" role="status">
          {text}
        </p>
      ))}
      {i.last_error ? (
        <p className="card error small" role="alert">
          {i.last_error}
        </p>
      ) : null}

      {i.kind === "google" ? <GoogleSettings i={i} /> : <McpSettings i={i} />}

      {i.kind === "google" ? (
        <section className="card">
          <h2>Recent syncs</h2>
          {!runsRes.ok ? (
            <p className="error">{runsRes.error}</p>
          ) : runsRes.data.length === 0 ? (
            <p className="muted">No changes imported yet.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>When</th>
                  <th>Result</th>
                  <th>Details</th>
                </tr>
              </thead>
              <tbody>
                {runsRes.data.map((r) => (
                  <tr key={r.id} data-testid="run">
                    <td>{when(r.started_at)}</td>
                    <td>
                      <span className={`badge ${r.status === "succeeded" ? "badge-good" : "badge-bad"}`}>
                        {JOB_STATUS_LABELS[r.status]}
                      </span>
                    </td>
                    <td className={r.error ? "error small" : "small"}>{r.error ?? r.summary}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      ) : null}

      <details className="danger-zone">
        <summary className="button danger">Remove this connection</summary>
        <form action={removeIntegration} className="confirm">
          <input type="hidden" name="id" value={i.id} />
          <span className="muted small">
            Its stored credentials are deleted.
            {i.kind === "google" ? " Recorded emails stay." : " The assistant loses its tools."}
          </span>
          {i.kind === "google" && i.imported_events ? (
            <label className="checkbox small">
              <input type="checkbox" name="delete_imported" /> Also delete the {i.imported_events} imported events
            </label>
          ) : null}
          <button className="button danger solid">Yes, remove</button>
        </form>
      </details>
    </>
  );
}

function GoogleSettings({ i }: { i: Integration }) {
  return (
    <>
      <section className="card">
        <h2>What to use</h2>
        <form action={saveGoogle} className="form" aria-label="Google settings">
          <input type="hidden" name="id" value={i.id} />
          <label className="checkbox">
            <input type="checkbox" name="calendar" defaultChecked={i.calendar} /> Calendar: import events from the
            calendars ticked below
          </label>
          {i.calendars.length ? (
            <fieldset className="weekdays">
              <legend className="small">Calendars (unticking one removes its imported events)</legend>
              {i.calendars.map((c, n) => (
                <label key={c.id} className="checkbox">
                  <input type="checkbox" name={`cal_${n}`} defaultChecked={c.selected} /> {c.name}
                  {c.primary ? " (main)" : ""}
                </label>
              ))}
            </fieldset>
          ) : null}
          <label className="checkbox">
            <input type="checkbox" name="gmail" defaultChecked={i.gmail} /> Gmail: record emails with people in your
            contacts, and let the assistant search and read mail (read-only)
          </label>
          <div className="form-actions">
            <button className="button primary">Save</button>
          </div>
        </form>
        <p className="small muted">
          {plural(i.imported_events ?? 0, "event")} and {plural(i.imported_emails ?? 0, "email")} imported so far. Imported events mirror
          Google: change them in Google, since edits made here are overwritten by the next change there.
        </p>
      </section>
      <section className="card">
        <h2>Sign in again</h2>
        <p className="small muted">
          Needed when the sign-in expired, or to give access you did not tick the first time.
        </p>
        <form action={connectGoogle} className="form" aria-label="Sign in to Google again">
          <input type="hidden" name="id" value={i.id} />
          <label className="checkbox">
            <input type="checkbox" name="calendar" defaultChecked /> Calendar
          </label>
          <label className="checkbox">
            <input type="checkbox" name="gmail" defaultChecked /> Gmail
          </label>
          <div className="form-actions">
            <button className="button">Sign in with Google</button>
          </div>
        </form>
      </section>
    </>
  );
}

function McpSettings({ i }: { i: Integration }) {
  return (
    <>
      <section className="card">
        <div className="card-head">
          <h2>Tools</h2>
          <form action={refreshTools}>
            <input type="hidden" name="id" value={i.id} />
            <button className="button small">Refresh tools</button>
          </form>
        </div>
        {i.tools.length === 0 ? (
          <p className="muted">No tools listed. Check the connection below, then refresh.</p>
        ) : (
          <form action={saveMcp} className="form" aria-label="MCP tools">
            <input type="hidden" name="id" value={i.id} />
            <p className="small muted">
              <strong>Reads</strong> run as soon as the assistant asks. <strong>Changes</strong> follow your approval
              setting, and when held they wait in your inbox without running. The server&apos;s own &ldquo;read
              only&rdquo; label is only a hint.
            </p>
            <table>
              <thead>
                <tr>
                  <th>Use</th>
                  <th>Tool</th>
                  <th>Kind</th>
                </tr>
              </thead>
              <tbody>
                {i.tools.map((t) => (
                  <tr key={t.name} data-testid="mcp-tool">
                    <td>
                      <input type="checkbox" name={`on_${t.name}`} defaultChecked={t.enabled} aria-label={`Use ${t.name}`} />
                    </td>
                    <td>
                      <strong>{t.name}</strong>
                      {t.read_only_hint ? <span className="muted small"> (server says read-only)</span> : null}
                      <div className="small muted">{t.description}</div>
                    </td>
                    <td>
                      <select name={`perm_${t.name}`} defaultValue={t.permission} aria-label={`${t.name} kind`}>
                        <option value="read">Reads</option>
                        <option value="write">Changes</option>
                      </select>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="form-actions">
              <button className="button primary">Save tools</button>
            </div>
          </form>
        )}
      </section>
      <section className="card">
        <h2>Connection</h2>
        <form action={saveMcpConnection} className="form" aria-label="MCP connection">
          <input type="hidden" name="id" value={i.id} />
          {i.transport === "stdio" ? (
            <>
              <label>
                Command
                <input name="command" defaultValue={i.command ?? ""} required />
              </label>
              <label>
                Arguments (one per line)
                <textarea name="args" rows={2} defaultValue={i.args.join("\n")} />
              </label>
              <label>
                Environment variables{i.env_names.length ? ` (set: ${i.env_names.join(", ")})` : ""}: leave blank to
                keep them, or enter all of them again
                <textarea name="env" rows={2} placeholder="API_KEY=…" />
              </label>
            </>
          ) : (
            <>
              <label>
                URL
                <input name="url" defaultValue={i.url ?? ""} required />
              </label>
              <label>
                Headers{i.header_names.length ? ` (set: ${i.header_names.join(", ")})` : ""}: leave blank to keep them,
                or enter all of them again
                <textarea name="headers" rows={2} placeholder="Authorization: Bearer your-token" />
              </label>
              {i.header_names.length ? (
                <label className="checkbox small">
                  <input type="checkbox" name="clear_headers" /> Remove the stored headers
                </label>
              ) : null}
            </>
          )}
          <div className="form-actions">
            <button className="button">Save and reconnect</button>
          </div>
        </form>
      </section>
    </>
  );
}
