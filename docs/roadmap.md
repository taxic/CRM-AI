# Roadmap

Each phase ships a small, working, tested increment. A phase starts only once
the previous one is complete and verified.

| Phase | Scope | Status |
| --- | --- | --- |
| 1. Foundation | Repo structure, backend + frontend, Docker Compose, PostgreSQL, Ollama connectivity and model selection, config, logging, errors, tests, docs | **Done** |
| 2. Core data model | People, tasks, projects, events, commitments, interactions, relationships; timestamps, status and provenance | **Done** |
| 3. Calendar and tasks | Create, view, update and complete tasks and events | **Done** |
| 4. AI foundation | One agent on Ollama: understand requests, retrieve context, create/update tasks through validated operations; capability tests before relying on tool calling | **Done** |
| 5. Memory and context | Contextual retrieval (pgvector), structured memory, provenance | **Done** |
| 6. Automation | Background execution, scheduling, triggers, retries, reminders (APScheduler first) | **Done** |
| 7. Integrations | MCP client support and integration management; one integration first (Google Calendar + Gmail, read-only) | **Done** |
| 8. Intelligence | Prioritisation, briefings, relationship intelligence, follow-ups; assistant on LangGraph (pause for approvals, resume) | **Done** (pending review) |

After the phases: health and fitness tracking (measurements and workouts).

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
* ~~Context is a fixed snapshot plus keyword search; semantic retrieval and
  long-term memory are Phase 5.~~ Added in Phase 5.
* No authentication yet, so anyone who can reach the UI can use the assistant.

## Phase 5 known gaps

* Verified with a simulated embedding model and a simulated chat model (unit
  tests with real PostgreSQL + pgvector, and a browser run). Search quality
  and `SEARCH_MIN_SIMILARITY` need a check with a real embedding model such as
  `nomic-embed-text`.
* Indexing happens on the way into a search or chat, a bounded batch at a
  time, plus a manual reindex. A background indexer comes with Phase 6.
* Vectors are compared exactly (no HNSW/IVFFlat index), which is fast for a
  personal data set of tens of thousands of records; an index can be added
  per model once the dimension is fixed.
* The assistant saves memories without asking; there is no approval step yet
  (Phase 6). Every save is visible in the reply, audited, and can be edited or
  forgotten on the Memory page.
* No automatic merging of near-duplicate memories: only exact duplicates are
  caught. Contradicting memories are corrected by the assistant
  (`update_memory`) or by hand.
* Memories can be linked to a person or project through the API, but the UI
  does not set those links yet (people and projects still have no screens).

## Phase 6 known gaps

* Verified with a simulated chat and embedding model (unit tests against real
  PostgreSQL, and a browser run with the worker as its own process). The first
  real check of an assistant automation is on the user's server.
* Notifications are in-app only (the Inbox). Email, push or chat delivery
  comes with integrations (Phase 7).
* Automatic reminder offsets are global settings; there is no per-task or
  per-event offset, but any automatic reminder can be cancelled and custom
  ones added.
* Automations are time-based (daily at a time, or every N minutes). Triggers
  on events ("when a task becomes overdue", "when an email arrives") are not
  in yet; overdue/due-soon checks can be expressed as a scheduled prompt.
* A missed daily run (worker stopped) runs once when the worker comes back,
  not once per missed day. Reminders more than 10 minutes late are dropped.
* Approvals cover single actions. An approved action runs exactly as proposed;
  the assistant is not resumed afterwards (no multi-step plans; LangGraph is
  deferred to Phase 8).
* The worker is a single active process with a standby takeover (Postgres
  advisory lock), not a distributed queue; Redis/Celery is not needed at this
  scale.

## Phase 7 known gaps

* Google is read-only and one-way: events come into the app, nothing is
  written back, and local edits to imported events are overwritten by the
  next change in Google. Two-way sync is a later step.
* Changed or cancelled single occurrences of a repeating Google event are not
  imported (the app cannot store occurrence exceptions yet), so a moved or
  cancelled instance still shows at its original time.
* Gmail only records emails with people who already exist (matched by email
  address); suggesting new people or commitments from mail is Phase 8.
* Google apps left in "Testing" mode need a new sign-in every 7 days.
* MCP: one connection per tool call (no persistent sessions, no server-sent
  notifications, prompts or resources); stdio servers run inside the backend
  container and are off by default. An MCP server's "read-only" label is only a
  hint: the user decides each tool's tier.
* Verified against a fake Google API and a local MCP server only; a real
  Google sign-in still needs a check on Raquel's machine.

## Phase 8 known gaps

* Verified with a simulated model (unit tests against real PostgreSQL, and a
  browser run with a fake Ollama). The briefing summary, promise extraction
  and the assistant's continuation after approvals need a check with a real
  model such as qwen3:8b; prompts may need tuning.
* Promises are found in the Gmail preview (about 200 characters), not the
  full email body, so longer emails can be missed.
* "Reply needed" and "no reply yet" match by person, not by thread: any later
  email from or to that person counts as an answer. Thread ids are now
  recorded for new emails, ready for a stricter rule.
* Follow-up wording uses DEFAULT_TIMEZONE for dates (the worker does not know
  the browser's zone); set it to your own zone.
* Priorities are rule-based with fixed weights; the weights are not yet
  settings, and the model is not asked to rank.
* A paused assistant run is resumed only after every approval it proposed is
  decided; approvals left pending keep it paused indefinitely.
* People still have one email address; a contact who writes from two
  addresses is matched on one only.

## Health and fitness known gaps

* The assistant tools are verified with a simulated model only; they need a
  check with a real one such as qwen3:8b.
* Logging needs a connection to the server: there is no offline queue.
* No goals, saved programmes, food, sleep or photos. Importing from a watch or
  Android's Health Connect needs a native Android app.
