import { RefreshButton } from "@/components/RefreshButton";
import { StatusBadge } from "@/components/StatusBadge";
import { fetchSystemStatus, formatBytes, roleLabel } from "@/lib/api";

// Always render with live data; never cache health checks.
export const dynamic = "force-dynamic";

export default async function StatusPage() {
  const result = await fetchSystemStatus();

  if (!result.ok) {
    return (
      <>
        <PageHeader status="unavailable" />
        <section className="card">
          <h2>Backend API</h2>
          <p className="error">{result.error}</p>
          <p className="muted">
            The dashboard expects the API at <code>{result.backendUrl}</code> (set{" "}
            <code>BACKEND_URL</code>).
          </p>
        </section>
      </>
    );
  }

  const { api, database, models, worker } = result.data;

  return (
    <>
      <PageHeader status={result.data.status} />

      <div className="grid">
        <section className="card" data-testid="api-card">
          <div className="card-head">
            <h2>Backend API</h2>
            <StatusBadge status={api.status} />
          </div>
          <dl>
            <dt>Version</dt>
            <dd>{api.version}</dd>
            <dt>Environment</dt>
            <dd>{api.environment}</dd>
            <dt>Checked</dt>
            <dd>{new Date(api.time).toLocaleString()}</dd>
          </dl>
        </section>

        <section className="card" data-testid="db-card">
          <div className="card-head">
            <h2>PostgreSQL</h2>
            <StatusBadge status={database.status} />
          </div>
          {database.status === "ok" ? (
            <dl>
              <dt>Server</dt>
              <dd>{database.server_version}</dd>
              <dt>Migration</dt>
              <dd>{database.migration_revision ?? "none applied"}</dd>
              <dt>Latency</dt>
              <dd>{database.latency_ms} ms</dd>
            </dl>
          ) : (
            <p className="error">{database.error}</p>
          )}
        </section>

        <section className="card" data-testid="ollama-card">
          <div className="card-head">
            <h2>Ollama</h2>
            <StatusBadge status={models.status} />
          </div>
          <dl>
            <dt>Endpoint</dt>
            <dd>
              <code>{models.provider.base_url}</code>
            </dd>
            {models.provider.reachable ? (
              <>
                <dt>Version</dt>
                <dd>{models.provider.version}</dd>
                <dt>Latency</dt>
                <dd>{models.provider.latency_ms} ms</dd>
              </>
            ) : null}
            <dt>Cloud models</dt>
            <dd>{models.cloud_models_enabled ? "Enabled" : "Disabled (local only)"}</dd>
          </dl>
          {models.provider.error ? <p className="error">{models.provider.error}</p> : null}
        </section>

        {worker ? (
          <section className="card" data-testid="worker-card">
            <div className="card-head">
              <h2>Worker</h2>
              <StatusBadge status={worker.status} />
            </div>
            {worker.status === "ok" || worker.status === "stale" ? (
              <dl>
                <dt>Running on</dt>
                <dd>{worker.in_api ? `${worker.host} (inside the API)` : worker.host}</dd>
                <dt>Last seen</dt>
                <dd>{worker.last_seen_at ? new Date(worker.last_seen_at).toLocaleString() : "never"}</dd>
                <dt>Jobs</dt>
                <dd className="small">{worker.jobs.join(", ")}</dd>
              </dl>
            ) : null}
            {worker.detail ? <p className={worker.status === "ok" ? "muted" : "error"}>{worker.detail}</p> : null}
          </section>
        ) : null}
      </div>

      <section className="card">
        <h2>Model roles</h2>
        <p className="muted">
          Each workload uses the model set in its environment variable. Models are never downloaded
          automatically.
        </p>
        <table>
          <thead>
            <tr>
              <th>Role</th>
              <th>Model</th>
              <th>Status</th>
              <th>Capabilities</th>
            </tr>
          </thead>
          <tbody>
            {models.roles.map((r) => (
              <tr key={r.role} data-testid={`role-${r.role}`}>
                <td>
                  <strong>{r.role}</strong>
                  <div className="muted small">MODEL_{r.role.toUpperCase()}</div>
                </td>
                <td>{r.model ? <code>{r.model}</code> : <span className="muted">unset</span>}</td>
                <td title={roleLabel(r.status)}>
                  <StatusBadge status={r.status} />
                  {r.warning ? <div className="muted small">{r.warning}</div> : null}
                </td>
                <td className="small">
                  {r.capabilities?.raw.length ? r.capabilities.raw.join(", ") : "—"}
                  {r.capabilities?.context_length ? (
                    <div className="muted">{r.capabilities.context_length.toLocaleString()} ctx</div>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="card">
        <h2>Installed models</h2>
        {models.installed_models.length === 0 ? (
          <p className="muted">
            {models.provider.reachable
              ? "No models installed. Install one explicitly, e.g. `ollama pull <model>`."
              : "Ollama is not reachable."}
          </p>
        ) : (
          <ul className="models">
            {models.installed_models.map((m) => (
              <li key={m.name}>
                <code>{m.name}</code>
                <span className="muted small">
                  {[m.parameter_size, m.quantization, formatBytes(m.size_bytes)]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

function PageHeader({ status }: { status: string }) {
  return (
    <div className="page-head">
      <div>
        <h1>System status</h1>
        <p className="muted">Health of the API, database, local model runtime and background worker.</p>
      </div>
      <div className="page-actions">
        <StatusBadge status={status} />
        <RefreshButton />
      </div>
    </div>
  );
}
