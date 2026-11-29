# Personal Operations System

A self-hosted, AI-powered personal operations system: a digital chief of staff
that keeps track of your tasks, commitments, people, projects and schedule so
nothing important gets lost.

It runs entirely on infrastructure you control. Local models via
[Ollama](https://ollama.com) are the default; no cloud AI is used.

> **Status: Phase 2 (core data model).** The stack runs end to end, reports
> the health of the API, database and local model runtime, and stores people,
> projects, tasks, events, commitments and interactions with their
> relationships, provenance and a full audit trail, through a REST API. The
> task/calendar UI and the AI agent arrive in later phases; see
> [docs/roadmap.md](docs/roadmap.md).

## What's in the box

| Service | Tech | Port (localhost only) |
| --- | --- | --- |
| `frontend` | Next.js, React, TypeScript | 3000 |
| `backend` | Python, FastAPI, Pydantic, SQLAlchemy, Alembic | 8000 (`/docs` for the API) |
| `postgres` | PostgreSQL 16 with pgvector available | 5432 |
| `ollama` | Ollama (optional compose profile) | 11434 |

Architecture and design decisions: [docs/architecture.md](docs/architecture.md).

## Quick start

Requirements: Docker with Docker Compose v2.

```bash
cp .env.example .env
# edit .env: set POSTGRES_PASSWORD at minimum
```

Then pick how you run Ollama.

**A. You already run Ollama on this machine** (recommended on macOS for GPU
access). Leave `OLLAMA_BASE_URL=http://host.docker.internal:11434` and run:

```bash
docker compose up -d --build        # or: make up
```

On Linux, a native Ollama listens on 127.0.0.1 by default, which containers
cannot reach. Start it with `OLLAMA_HOST=0.0.0.0 ollama serve` (or set that in
its systemd unit) and keep the port firewalled from the outside.

**B. Run Ollama in Docker too.** Set `OLLAMA_BASE_URL=http://ollama:11434` in
`.env`, then:

```bash
docker compose --profile ollama up -d --build    # or: make up-ollama
```

Open http://localhost:3000. You should see the API and PostgreSQL as **OK**,
and Ollama as reachable but **Degraded** until you configure a model.

The application starts without any model installed, and never downloads one
on its own.

## Choosing and installing models

Models are assigned per workload in `.env`:

```bash
MODEL_CHAT=qwen3:8b
MODEL_EXTRACTION=qwen3:8b
MODEL_EMBEDDING=nomic-embed-text
```

Install them explicitly:

```bash
ollama pull qwen3:8b                      # native Ollama
make pull-model MODEL=qwen3:8b            # Ollama in Docker
```

Then restart the backend (`docker compose up -d backend`) and press
**Re-check** on the dashboard. Each role shows whether its model is installed
and what capabilities Ollama reports for it (tools, embedding, vision,
thinking, context length). The names above are only examples: pick models by
the capabilities you need and what your hardware can run.

Check from the command line:

```bash
make models          # same as: curl http://127.0.0.1:8000/api/health/ollama
```

## Using the data API

Interactive docs for every endpoint are at http://localhost:8000/docs. A quick
example:

```bash
API=http://127.0.0.1:8000/api
# Record where the information came from, then the commitment found in it.
curl -s -X POST $API/sources -H 'content-type: application/json' \
  -d '{"kind": "email", "external_id": "<msg-1@example.com>", "excerpt": "I will send the deck by Friday"}'
curl -s -X POST $API/commitments -H 'content-type: application/json' \
  -d '{"title": "Send the deck", "direction": "outgoing", "due_at": "2026-12-04T17:00:00Z", "source_id": "<source id>"}'
curl -s "$API/activity?limit=5"      # what changed, and who changed it
```

What each entity holds, how relationships and provenance work, and every
filter: [docs/architecture.md](docs/architecture.md#core-data-model-phase-2).

## Configuration

All settings are environment variables; see [.env.example](.env.example) for
the full list with comments. The important ones:

| Variable | Default | Meaning |
| --- | --- | --- |
| `POSTGRES_PASSWORD` | (required) | Database password |
| `OLLAMA_BASE_URL` | `http://host.docker.internal:11434` | Where Ollama is |
| `OLLAMA_TIMEOUT_SECONDS` | `120` | Timeout for model calls |
| `OLLAMA_HEALTH_TIMEOUT_SECONDS` | `5` | Timeout for health checks |
| `MODEL_CHAT` / `MODEL_EXTRACTION` / `MODEL_EMBEDDING` | unset | Model per workload |
| `CLOUD_MODELS_ENABLED` | `false` | Cloud providers are not implemented; stays off |
| `LOG_LEVEL` / `LOG_FORMAT` | `INFO` / `text` | `json` for structured logs |

## Development

Backend (Python 3.12+):

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
pytest -q                      # DB tests are skipped unless TEST_DATABASE_URL is set
ruff check . && ruff format --check .
uvicorn app.main:app --reload  # needs DATABASE_URL pointing at a Postgres
```

Run the backend tests in the backend container. They use a separate
`opsys_test` database (created automatically) and never touch your data:

```bash
make test-backend
```

Outside Docker, point `TEST_DATABASE_URL` at a throwaway database whose name
contains `test`. The tests empty its tables, and refuse to run against any
other database name.

Frontend (Node 22+):

```bash
cd frontend
npm ci
BACKEND_URL=http://localhost:8000 npm run dev
npm run typecheck && npm run lint && npm test
```

Database migrations (Alembic) run automatically when the backend container
starts. To create one: `cd backend && alembic revision -m "describe change"`.

## Backups

```bash
make backup                                        # writes backups/opsys-<timestamp>.dump
make restore FILE=backups/opsys-<timestamp>.dump   # replaces all current data
```

`backups/` is git-ignored. Copy dumps off the machine for real protection.

## Security notes

* Every published port binds to `127.0.0.1`. Do not expose the stack to a
  network until authentication is added (planned).
* `.env` is git-ignored. Secrets are never sent to models.
* No cloud model is used, and personal data never leaves the machine.

## Stopping

```bash
docker compose --profile ollama down    # data is kept in named volumes
```
