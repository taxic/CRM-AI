# Roadmap

Each phase ships a small, working, tested increment. A phase starts only once
the previous one is complete and verified.

| Phase | Scope | Status |
| --- | --- | --- |
| 1. Foundation | Repo structure, backend + frontend, Docker Compose, PostgreSQL, Ollama connectivity and model selection, config, logging, errors, tests, docs | **Done** |
| 2. Core data model | People, tasks, projects, events, commitments, interactions, relationships; timestamps, status and provenance | **Done** |
| 3. Calendar and tasks | Create, view, update and complete tasks and events | Next |
| 4. AI foundation | One agent on Ollama: understand requests, retrieve context, create/update tasks through validated operations; capability tests before relying on tool calling | |
| 5. Memory and context | Contextual retrieval (pgvector), structured memory, provenance | |
| 6. Automation | Background execution, scheduling, triggers, retries, reminders (APScheduler first) | |
| 7. Integrations | MCP client support and integration management; one integration first | |
| 8. Intelligence | Prioritisation, briefings, relationship intelligence, follow-ups | |

## Phase 1 known gaps

* No authentication yet (stack binds to localhost only).
* ~~No database backups yet.~~ Added in Phase 2: `make backup` / `make restore`.
* The backend image includes dev dependencies so tests can run inside it; a
  slimmer production target can be split out later.

## Phase 2 known gaps

* The data API has no UI yet; Phase 3 adds task and calendar screens.
* Events have no recurrence, time zone of origin or reminders yet.
* People have a single email and phone; multiple identities per person (for
  matching senders across services) come with integrations in Phase 7.
* Link endpoints are validated by the service layer, not by foreign keys, so
  rows written to the database by hand bypass that check.
* Lists return at most 200 items per page; `GET /api/sources/{id}` lists at
  most 200 derived records per entity type.
