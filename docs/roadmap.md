# Roadmap

Each phase ships a small, working, tested increment. A phase starts only once
the previous one is complete and verified.

| Phase | Scope | Status |
| --- | --- | --- |
| 1. Foundation | Repo structure, backend + frontend, Docker Compose, PostgreSQL, Ollama connectivity and model selection, config, logging, errors, tests, docs | **Done** |
| 2. Core data model | People, tasks, projects, events, commitments, interactions, relationships; timestamps, status and provenance | Next |
| 3. Calendar and tasks | Create, view, update and complete tasks and events | |
| 4. AI foundation | One agent on Ollama: understand requests, retrieve context, create/update tasks through validated operations; capability tests before relying on tool calling | |
| 5. Memory and context | Contextual retrieval (pgvector), structured memory, provenance | |
| 6. Automation | Background execution, scheduling, triggers, retries, reminders (APScheduler first) | |
| 7. Integrations | MCP client support and integration management; one integration first | |
| 8. Intelligence | Prioritisation, briefings, relationship intelligence, follow-ups | |

## Phase 1 known gaps

* No authentication yet (stack binds to localhost only).
* No database backups yet (no data to back up yet).
* The backend image includes dev dependencies so tests can run inside it; a
  slimmer production target can be split out later.
