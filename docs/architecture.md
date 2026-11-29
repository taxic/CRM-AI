# Architecture (Phase 1)

This document records how the system is put together today and why. It grows
with each phase; decisions that are hard to reverse are listed at the end.

## Services

```
 browser ──► frontend (Next.js, :3000)
                │  server-side HTTP (BACKEND_URL)
                ▼
            backend (FastAPI, :8000) ──► postgres (pgvector/pg16, :5432)
                │
                └── HTTP ──► ollama (:11434, host install or `ollama` compose profile)
```

* **frontend** renders the dashboard. It calls the backend's REST API from
  Next.js server components, so the browser never needs direct access to the
  backend. It contains no business logic and never talks to Ollama.
* **backend** owns all business logic, data access and model access. Its API
  is documented by OpenAPI at `/docs` (Swagger UI) and `/openapi.json`.
* **postgres** is the source of truth. The pgvector image is used so semantic
  retrieval can be switched on later with `CREATE EXTENSION vector`, but the
  extension is not enabled yet.
* **ollama** is a separate service reached only over its HTTP API. The backend
  starts and serves requests whether or not Ollama is running.

All published ports bind to `127.0.0.1`.

## Backend layout

```
backend/app/
  main.py          app factory: lifespan, CORS, request-id middleware, routers
  core/config.py   all settings, from environment variables (pydantic-settings)
  core/logging.py  text or JSON logs, every line tagged with the request id
  core/errors.py   one error envelope: {"error": {code, message, request_id}}
  db/session.py    async SQLAlchemy engine + a non-raising health check
  db/base.py       declarative base (models arrive in Phase 2)
  llm/base.py      provider-neutral interface, capability model, typed errors
  llm/ollama.py    Ollama implementation (version, tags, show; never pull)
  llm/service.py   combines provider health with configured model roles
  api/health.py    /api/health, /api/health/db, /api/health/ollama, /api/status
backend/alembic/   migrations; 0001_baseline is empty and marks the starting point
```

## API (Phase 1)

| Endpoint | Purpose | Status codes |
| --- | --- | --- |
| `GET /api/health` | Liveness, no dependencies | 200 |
| `GET /api/health/db` | PostgreSQL reachable, server version, migration revision | 200 / 503 |
| `GET /api/health/ollama` | Ollama reachable, installed models, status of each model role | 200 / 503 when unreachable |
| `GET /api/status` | All of the above in one response, for the dashboard | 200 |

`/api/status` reports `ok`, `degraded` (DB fine, but Ollama is down or a
configured model is missing, or no model is configured yet) or `unavailable`
(database down).

## Model layer

Application code never calls Ollama directly. It asks for the provider built
from settings and refers to models by **role**:

| Role | Env var | Intended use |
| --- | --- | --- |
| `chat` | `MODEL_CHAT` | conversation, reasoning, tool selection |
| `extraction` | `MODEL_EXTRACTION` | pulling tasks/commitments/facts from text |
| `embedding` | `MODEL_EMBEDDING` | vectors for semantic retrieval |

No model names exist in code. An unset role is reported as `not_configured`;
a configured but missing model is `not_installed` with the exact `ollama pull`
command to fix it. Nothing ever downloads a model automatically.

For each installed model the backend reads `/api/show` and reports the
capabilities Ollama declares (`completion`, `tools`, `embedding`, `vision`,
`thinking`) and the context length. Unknown capabilities are `null` and must be
treated as unsupported until tested. Phase 4 will add real capability probes
before relying on tool calling or structured output.

Provider errors are typed (`ProviderUnavailableError`, `ProviderTimeoutError`,
`ModelNotFoundError`), so callers can degrade gracefully.

## Key decisions

1. **Small internal provider interface instead of LiteLLM (for now).** Only
   one provider exists, and LiteLLM's main value is many providers. The
   interface (`ModelProvider`) is small enough that a LiteLLM-backed
   implementation can be added behind it when a cloud provider is actually
   wanted. `CLOUD_MODELS_ENABLED` is `false` and nothing reads personal data
   yet; any future cloud provider must check it plus a per-data policy.
2. **Ollama outside the backend container, optional in Compose.** Many users
   already run Ollama natively (best for GPU access on macOS). The `ollama`
   profile is there for a fully containerised setup.
3. **Async SQLAlchemy 2 + Alembic.** Migrations from day one so Phase 2 starts
   with a real schema history. Migrations run on backend container start.
4. **No Redis, Celery, LangGraph or MCP yet.** They belong to later phases and
   would be unused scaffolding now. APScheduler is the planned first step for
   background work (Phase 6).
5. **Health checks never raise and never block startup.** The API always comes
   up and reports what is wrong instead of crash-looping.
6. **Server-side data fetching in the frontend.** Keeps the backend off the
   public network path and avoids CORS for the dashboard. CORS is still
   configured (`CORS_ORIGINS`) for future browser-side calls.

## Not yet in place (by design)

* Authentication. The stack binds to localhost only. Auth is required before
  exposing it on a network and is planned alongside Phase 3/4 when there is
  user data to protect.
* Database backups. To be added with Phase 2 when there is data worth backing up.
