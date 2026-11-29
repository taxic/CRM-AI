# Roadmap

Each phase ships a small, working, tested increment. A phase starts only once
the previous one is complete and verified.

| Phase | Scope | Status |
| --- | --- | --- |
| 1. Foundation | Repo structure, backend + frontend, Docker Compose, PostgreSQL, Ollama connectivity and model selection, config, logging, errors, tests, docs | **Done** |
| 2. Core data model | People, tasks, projects, events, commitments, interactions, relationships; timestamps, status and provenance | **Done** |
| 3. Calendar and tasks | Create, view, update and complete tasks and events | **Done** |
| 4. AI foundation | One agent on Ollama: understand requests, retrieve context, create/update tasks through validated operations; capability tests before relying on tool calling | **Done** |
| 5. Memory and context | Contextual retrieval (pgvector), structured memory, provenance | Next |
| 6. Automation | Background execution, scheduling, triggers, retries, reminders (APScheduler first) | |
| 7. Integrations | MCP client support and integration management; one integration first | |
| 8. Intelligence | Prioritisation, briefings, relationship intelligence, follow-ups | |

## Phase 1 known gaps

* No authentication yet (stack binds to localhost only).
* ~~No database backups yet.~~ Added in Phase 2: `make backup` / `make restore`.
* The backend image includes dev dependencies so tests can run inside it; a
  slimmer production target can be split out later.

## Phase 2 known gaps

* ~~The data API has no UI yet.~~ Phase 3 added task and calendar screens.
* ~~Events have no recurrence or time zone of origin.~~ Added in Phase 3. Reminders come with automation (Phase 6).
* People have a single email and phone; multiple identities per person (for
  matching senders across services) come with integrations in Phase 7.
* Link endpoints are validated by the service layer, not by foreign keys, so
  rows written to the database by hand bypass that check.
* Lists return at most 200 items per page; `GET /api/sources/{id}` lists at
  most 200 derived records per entity type.

## Phase 3 known gaps

* Repeating events are edited and deleted as a whole series; changing or
  skipping one occurrence is not supported yet.
* The week view is a list per day, not an hourly time grid.
* Tasks and events are not linked from the UI yet (the API supports links);
  people, projects, commitments and interactions still have no screens.
* The task list shows at most 200 open tasks.
* No reminders or notifications yet (Phase 6), and no sync with external
  calendars (Phase 7).

## Phase 4 known gaps

* Verified against a simulated Ollama (unit tests, and an end-to-end browser
  run with a fake Ollama server), not yet against a real model: the cloud
  build environment cannot download models. First real-model check is on
  the user's server; prompts may need tuning per model.
* No approval step: task create/update run automatically (and can be turned
  off with `ASSISTANT_ALLOW_WRITES=false`). Approval-gated actions come with
  LangGraph interrupts in Phase 6.
* The assistant manages tasks only; it reads but cannot change events,
  people, projects or commitments.
* Replies are not streamed; the page waits for the whole answer.
* Capability test results are cached in memory and re-run after a backend
  restart (two short model calls).
* Context is a fixed snapshot plus keyword search; semantic retrieval and
  long-term memory are Phase 5.
* No authentication yet, so anyone who can reach the UI can use the assistant.
