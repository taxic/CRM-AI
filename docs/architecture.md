# Architecture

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

            worker (same image, `python -m app.worker`) ──► postgres, ollama
```

* **frontend** renders the inbox, task list, calendar, assistant chat, memory, automations and status dashboard. It reads
  from the backend's REST API in Next.js server components and writes through
  Next.js server actions, so the browser never needs direct access to the
  backend. It contains no business logic and never talks to Ollama.
* **backend** owns all business logic, data access and model access. Its API
  is documented by OpenAPI at `/docs` (Swagger UI) and `/openapi.json`.
* **postgres** is the source of truth. It runs the pgvector image; migration
  0005 enables the `vector` extension for semantic search.
* **worker** runs background jobs on APScheduler: reminders, scheduled
  automations, search indexing and housekeeping. It shares the backend's code
  and database and exposes no port.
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
  db/base.py       declarative base with a constraint naming convention
  models/          ORM models: core entities, sources, links, activity log
  schemas/         Pydantic request/response models (the API contract)
  services/        validated, audited operations; the only code that writes data
  llm/base.py      provider-neutral interface, capability model, typed errors
  llm/ollama.py    Ollama implementation (version, tags, show, chat; never pull)
  llm/service.py   combines provider health with configured model roles
  llm/capabilities.py  live tool-calling / structured-output tests, mode choice
  agent/assistant.py   the agent loop, mode fallback, conversation storage
  agent/tools.py       the assistant's tools (validated, audited service calls)
  agent/context.py     context snapshot sent with every request
  agent/prompts.py     system prompts per mode (and memory rules)
  models/memory.py     memories and the embeddings index
  services/search.py   documents, indexing, hybrid search (pgvector + keyword)
  api/search.py        /api/search, /api/search/status, /api/search/reindex
  api/assistant.py     /api/assistant: status, capability test, chat, conversations
  api/health.py    /api/health, /api/health/db, /api/health/ollama, /api/status
  api/entities.py  CRUD routes for people, projects, tasks, events, commitments, interactions
  api/provenance.py sources, links, activity log
  api/calendar.py  /api/calendar: event occurrences and tasks due in a range
  services/recurrence.py  time zones and repeat expansion (pure functions)
  models/automation.py reminders, notifications, automations, approvals, job runs, heartbeat
  services/reminders.py   planning automatic reminders, firing due ones, custom reminders
  services/notifications.py  the inbox (read, dismiss, snooze)
  services/automations.py    automation CRUD and next-run bookkeeping
  services/schedule.py       next run of a daily/interval schedule (pure, DST-safe)
  agent/approvals.py   approve (carry out) or reject a held assistant action
  api/automation.py    /api/reminders, /notifications, /automations, /approvals, /worker
  worker/service.py    the worker: advisory lock, APScheduler, retries, heartbeat
  worker/jobs.py       the jobs themselves
  agent/graph.py       Phase 8: the assistant loop as a LangGraph graph (pause/resume)
  agent/checkpoint.py  LangGraph checkpoints in the app's database and transaction
  services/priorities.py     task ranking with reasons
  services/relationships.py  last contact, rhythm and health per person
  services/suggestions.py    follow-up detection, accept / dismiss / snooze
  services/briefing.py       the daily briefing and its optional model summary
  api/intelligence.py  /api/priorities, /relationships, /people/{id}/insights, /suggestions, /briefing
  models/fitness.py, services/fitness.py, api/fitness.py
                       /api/fitness: body measurements, exercises and workouts
  integrations/        Phase 7: secrets.py (encryption), google.py (OAuth + API calls),
                       google_sync.py (calendar/mail import), mcp.py (MCP client),
                       tools.py (Gmail and MCP tools for the assistant)
  services/integrations.py   adding, signing in, choosing what to import
  api/integrations.py  /api/integrations
backend/alembic/   migrations: 0001_baseline (empty), 0002_core_data_model,
                   0003_event_tz_recurrence, 0004_assistant_conversations,
                   ... 0008_intelligence (agent runs/checkpoints, suggestions, briefings),
                   0009_fitness (measurements, exercises, workouts, starter lists),
                   0005_memory_and_embeddings, 0006_automation
```

## Health API

| Endpoint | Purpose | Status codes |
| --- | --- | --- |
| `GET /api/health` | Liveness, no dependencies | 200 |
| `GET /api/health/db` | PostgreSQL reachable, server version, migration revision | 200 / 503 |
| `GET /api/health/ollama` | Ollama reachable, installed models, status of each model role | 200 / 503 when unreachable |
| `GET /api/status` | All of the above in one response, for the dashboard | 200 |

`/api/status` reports `ok`, `degraded` (DB fine, but Ollama is down or a
configured model is missing, or no model is configured yet) or `unavailable`
(database down).

## Core data model (Phase 2)

PostgreSQL is the source of truth. Every table uses UUID primary keys and
timezone-aware timestamps (`created_at`, `updated_at`). Enumerated fields are
strings with named CHECK constraints rather than native Postgres enums, so
adding a value is a small migration.

```
                  ┌──────────── sources ◄──────── source_id (every record)
                  │
 projects ◄── project_id ── tasks
    ▲                       events ──── event_attendees ───► people
    └──────── project_id ── commitments ── person_id ──────► people
                            interactions ── interaction_participants ──► people

 entity_links:  (from_type, from_id) ──relation──► (to_type, to_id)   any two core entities
 activity_log:  actor, action, entity, summary, changes               every write
```

| Entity | What it is | Status values | Notable fields |
| --- | --- | --- | --- |
| `people` | Anyone the user deals with | active, archived | email (case-insensitive index), organization, job_title, notes |
| `projects` | A body of work, professional or personal | active, on_hold, completed, cancelled, archived | start_date, target_date, completed_at |
| `tasks` | Work to be done | todo, in_progress, waiting, done, cancelled | priority (low/normal/high/urgent), due_at, completed_at, project |
| `events` | A block of time on the calendar | tentative, confirmed, cancelled | starts_at, ends_at (≥ starts_at), all_day, location, attendees with responses |
| `commitments` | A promise: `outgoing` (user owes) or `incoming` (owed to user) | open, fulfilled, cancelled | person (the other party), due_at, fulfilled_at, project |
| `interactions` | Something that happened: email, meeting, call, message, note | (none) | occurred_at, direction, summary, participants with roles |

**Tasks and events are separate.** A task is something to do and does not
occupy time; an event occupies time. When a task is worked on in a meeting,
the two are linked (`task scheduled_as event`), not merged.

**Relationships.** Relationships every record of a type has are foreign keys
(task → project, commitment → person, event attendees, interaction
participants). Everything else is an `entity_links` row: a directed, typed
link between any two core entities, read as "from relation to", for example
`task derived_from interaction`, `person reports_to person`,
`commitment about event`. Relations are snake_case strings; the common
vocabulary is served at `GET /api/links/relations`. Because link endpoints
are polymorphic they are not foreign keys: the service layer checks both ends
exist and deletes an entity's links when the entity is deleted.

**Provenance.** Every record carries `origin` (who created it: `user`,
`assistant`, `integration`, `system`) and an optional `source_id`. A
`sources` row describes where information came from (kind, external id, URI,
the exact excerpt, when it was captured, free-form metadata). Sources are
append-only and idempotent on `(kind, external_id)`, so re-importing the same
email reuses its source. `GET /api/sources/{id}` lists every record derived
from a source.

**Status timestamps.** The service sets `completed_at` / `fulfilled_at` when
a task, project or commitment enters its done state and clears it when the
record is reopened. Clients never set them directly.

**Audit trail.** Every create, update and delete, including link changes and
attendee/participant changes, writes an `activity_log` row in the same
transaction: who did it, what changed (`{"field": [old, new]}` for updates, a
snapshot for creates and deletes). Updates that change nothing are not
logged. The log is append-only and readable at `GET /api/activity`.

**Service layer.** `app/services` is the only code that writes these tables.
Each operation validates references (unknown `project_id`, `person_id` or
`source_id` is a 422 with code `invalid_data`), applies business rules, and
records activity. Services flush but do not commit, so a caller can combine
several operations in one transaction. The API acts as `Actor.user`; the
Phase 4 agent will call the same functions as `Actor.assistant`.

## Data API

Each core entity has the same routes (`people`, `projects`, `tasks`, `events`,
`commitments`, `interactions`):

| Route | Purpose |
| --- | --- |
| `GET /api/<plural>` | List with filters, `q` search, `limit` (1–200, default 50) and `offset`. Returns `{items, total, limit, offset}` |
| `POST /api/<plural>` | Create (201) |
| `GET /api/<plural>/{id}` | Read (404 if missing) |
| `PATCH /api/<plural>/{id}` | Change only the fields sent; `null` clears an optional field; attendee/participant lists are replaced as a whole |
| `DELETE /api/<plural>/{id}` | Delete (204); removes its links, detaches dependants (e.g. tasks keep existing without a project) |

Filters: tasks by `status` (repeatable), `priority`, `project_id`,
`due_before`, `due_after`; events by `status`, `project_id`, `person_id`
(attendee), `window_start`/`window_end` (overlap); commitments by `status`,
`direction`, `person_id`, `project_id`, `due_before`; interactions by `kind`,
`person_id`, `occurred_after`, `occurred_before`; people and projects by
`status`.

| Route | Purpose |
| --- | --- |
| `POST /api/sources` | Record a source: 201 when new, 200 with the existing one for a repeated `kind` + `external_id` |
| `GET /api/sources`, `GET /api/sources/{id}` | List; one source with the records derived from it |
| `POST /api/links`, `GET /api/links?entity_type=&entity_id=`, `GET/DELETE /api/links/{id}` | Link entities; list links touching an entity at either end. A duplicate link is 409 |
| `GET /api/links/relations` | Suggested relation vocabulary |
| `GET /api/activity?entity_type=&entity_id=&actor=` | Audit log, newest first |
| `GET /api/calendar?start=&end=` | Event occurrences (repeats expanded) and tasks due in a range; see below |

All timestamps in requests must include a timezone offset (`Z` or `+02:00`);
naive timestamps are rejected. Unknown fields in a request body are rejected.
Full schemas are in the OpenAPI docs at `/docs`.

## Tasks and calendar (Phase 3)

**Time zones.** Every instant is stored in UTC. An event also stores the IANA
zone it was scheduled in (`timezone`, default `UTC`). The frontend detects the
viewer's zone in the browser, keeps it in a `tz` cookie (fallback:
`DEFAULT_TIMEZONE` for the frontend, then UTC), shows every time in that zone,
and converts form input from wall-clock time to UTC before calling the API.

* Timed events are placed on the viewer's days. An event booked for 10:00 in
  London appears at 05:00 for a viewer in New York.
* All-day events cover whole days in their own zone, with an exclusive end
  (`ends_at` is the next midnight), and keep their dates wherever they are
  viewed from.
* A task due date without a time is stored as 23:59 in the viewer's zone, and
  shown as just the date.

**Repeats.** `recurrence_rule` holds an RFC 5545 RRULE without DTSTART (for
example `FREQ=WEEKLY;BYDAY=MO`). DAILY, WEEKLY, MONTHLY and YEARLY are
accepted; `UNTIL` is a local date or time in the event's zone. Repeats are
expanded on the event's wall clock (python-dateutil), so a 09:00 meeting stays
at 09:00 local time across daylight-saving changes. Editing or deleting an
event applies to the whole series; single-occurrence exceptions (EXDATE,
RECURRENCE-ID) are not supported yet. The form offers presets (daily,
weekdays, weekly, monthly, yearly, with an optional end date) and keeps any
other rule it receives unchanged.

**Calendar endpoint.** `GET /api/calendar?start=&end=` (range up to 400 days)
returns `occurrences` (one per event repeat that overlaps the range, ordered by
start) and `tasks` (due in the range, cancelled excluded) as separate lists,
because tasks and events stay distinct. Results are capped at 2000 occurrences
and 500 tasks, with `truncated: true` when the cap is reached. Event ends are
exclusive: an event ending exactly at the range start is not included. The
`/api/events` list still returns series, not occurrences; with a window filter
it includes every repeating series that starts before `window_end`.

**UI.** `/tasks` has quick add, one-click completion, Open/Done tabs, search
and groups (overdue, today, upcoming, no due date); `/tasks/{id}` edits or
deletes a task. `/calendar` has week and month views showing event occurrences
and tasks due; `/calendar/events/new` and `/calendar/events/{id}` create, edit
and delete events. Deleting asks for a second click and is recorded in the
activity log like every other change.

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
treated as unsupported until tested; Phase 4's live capability tests (below)
decide what the assistant relies on.

`ModelProvider.chat()` is one non-streamed chat turn with optional tools
(JSON Schema function definitions) and an optional `response_schema` for
structured output. A model that refuses a feature raises
`CapabilityNotSupportedError`.

Provider errors are typed (`ProviderUnavailableError`, `ProviderTimeoutError`,
`ModelNotFoundError`), so callers can degrade gracefully.

## Assistant (Phase 4)

```
POST /api/assistant/chat
   │
   ├─ mode = capability tests for MODEL_CHAT (cached)      app/llm/capabilities.py
   │        tools ─ native tool calling passed
   │        json  ─ only schema-constrained JSON passed
   │        chat_only ─ neither
   ├─ context snapshot (overdue / next 7 days / events / commitments)   app/agent/context.py
   ├─ loop ≤ ASSISTANT_MAX_STEPS:                                         app/agent/assistant.py
   │     model ──► tool calls ──► ToolRegistry (validate, savepoint,     app/agent/tools.py
   │                              service layer as Actor.assistant)
   │           ◄── results (or readable errors) ───┘
   └─ save user message, tool calls, results and answer               assistant_* tables
```

**Capability tests, not claims.** What `/api/show` declares and what a model
does differ, so before relying on a feature the backend asks the model to
call a `record_number` tool with 42, and to return `{city, country}` for
Paris under a JSON schema. A model that declares no tool support skips the
tool test. Results are cached per model in memory; `POST
/api/assistant/capabilities/test` re-runs them, and `ASSISTANT_MODE` can
force a mode. If a forced or cached mode is rejected mid-chat, the agent drops
to the next mode (tools → json → chat_only) instead of failing.

**Tools are the permission boundary.** The model can only ask for registered
tools: `search_tasks`, `get_calendar`, `search_people`, `search_projects`,
`search_commitments` (read) and `create_task`, `update_task` (write, removed
entirely when `ASSISTANT_ALLOW_WRITES=false`). Arguments are validated by
Pydantic; each call runs in a savepoint and goes through the same services as
the REST API, so writes are validated, attributed to `assistant` in `origin`,
and recorded in the activity log. Mistakes (unknown id, bad date, unknown
tool) go back to the model as error results it can correct, never as
exceptions. Dates without an offset are read in the user's time zone (sent by
the UI, else `DEFAULT_TIMEZONE`), and a date alone means 23:59 that day, as in
the UI. Task ids may be given as an unambiguous prefix.

**Context.** Each request carries a short snapshot so common questions need
no tool calls at all, which is what lets an answers-only model still be
useful. Anything else is found with the read tools.

**Conversations** are stored in `assistant_conversations` and
`assistant_messages` (role `user`, `assistant`, `tool`; tool messages keep the
call's arguments and outcome). Messages are stored provider-neutrally and
rendered per mode, so a conversation survives a model or mode change. If the
model fails after the assistant already changed something, the change is kept
and the reply says the run was cut short; if it fails before, nothing is
saved and the API returns 503 with a code (`model_not_configured`,
`model_not_installed`, `model_unavailable`, `model_timeout`, `model_error`).

| Endpoint | Purpose |
| --- | --- |
| `GET /api/assistant/status` | Chat model, mode, last test results, available tools |
| `POST /api/assistant/capabilities/test` | Re-run the capability tests |
| `POST /api/assistant/chat` | `{message, conversation_id?, timezone?}` → reply, actions, mode |
| `GET /api/assistant/conversations[/{id}]` | Chat list; one chat with every message |
| `DELETE /api/assistant/conversations/{id}` | Delete a chat (its changes stay) |

The `/assistant` page shows the model and mode with an explanation, the chat
list, each answer with the actions behind it (linked to the task), and a
re-test button.

## Memory and context (Phase 5)

```
 user message ──► recall()                                        app/agent/context.py
                   ├─ standing preferences + instructions (always)
                   └─ SearchEngine.search(message)                 app/services/search.py
                        ├─ sync: embed new/changed records (bounded) ──► Ollama /api/embed
                        ├─ meaning: pgvector cosine distance, same model only
                        ├─ keyword: ILIKE over each type's search fields
                        └─ merge: reciprocal rank fusion
                  ──► "Things you remember" + "Records that may be related" in the prompt
                  ──► recalled items stored on the answer, shown in the chat
 model ──► remember / update_memory / search_memory tools ──► MemoryService (audited)
```

**Memories** (`memories` table, `EntityType.memory`) are core records like
tasks: UUID, timestamps, `origin`, `source_id`, activity log, links. Fields:
`content` (one statement), `kind` (`fact`, `preference`, `instruction`),
`status` (`active`, `archived` = forgotten but kept), optional `person_id` /
`project_id`, and `last_recalled_at` (bookkeeping; does not change
`updated_at` or the audit log). Routes are the standard CRUD set at
`/api/memories`; the list defaults to active memories.

**Provenance of saved memories.** When the assistant saves a memory, the
user's chat message is recorded once as a `message` source (exact text as
the excerpt, `uri` back to the chat, conversation and message ids in
metadata), and the memory points at it. The chat message's stored id is the
one in the source, so the trail is exact.

**Assistant tools.** `search_memory` (read) searches every record type;
`remember` and `update_memory` (write, so off with
`ASSISTANT_ALLOW_WRITES=false`) create and correct or archive memories.
Exact duplicates of an active memory are not saved twice. There is no delete
tool. `ASSISTANT_AUTO_MEMORY` switches the prompt between "save lasting facts
on your own" and "only when asked"; the tool exists either way.

**Search index.** `embeddings` holds one vector per (record, embedding
model), with a hash of the text that was embedded. The text is a short
document built per record type (`search.document()`). A record is waiting
when it has no vector for the current model or changed since it was
indexed; if its text hash is unchanged it is just marked current, so edits
to fields outside the document (e.g. priority) cost no model call. Deleting
a record deletes its vectors. The vector column has no fixed dimension and
queries always filter on the model, so models of any size can coexist and a
model switch only needs a reindex.

**Degrading.** No `MODEL_EMBEDDING`, model not installed, Ollama down: search
returns keyword results with a `notice`, the assistant's recall uses keyword
matches, and `/api/search/status` says why. Nothing fails because of it.

| Endpoint | Purpose |
| --- | --- |
| `GET /api/search?q=&types=&limit=` | Hybrid search; each hit has type, id, title, snippet, `matched_by` (`semantic`, `keyword`) and similarity |
| `GET /api/search/status` | Embedding model, whether it works, records vs indexed per type, waiting count |
| `POST /api/search/reindex` | Index everything waiting now (503 with a reason if the model is unusable) |
| `/api/memories` | CRUD, filters `kind`, `status` (default `active`), `person_id`, `project_id`, `q` |

## Automation (Phase 6)

**Worker.** `python -m app.worker` (the `worker` compose service) takes a
PostgreSQL advisory lock on a dedicated connection, then schedules its jobs
with APScheduler. A second worker waits as a standby and takes over if the
lock is released or its connection drops. Every tick it writes a heartbeat
row, which `/api/worker` and `/api/status` read.

| Job | Every | Does |
| --- | --- | --- |
| `reminders` | `WORKER_TICK_SECONDS` (30 s) | plan automatic reminders, send due ones to the inbox |
| `automations` | `WORKER_TICK_SECONDS` | run automations whose `next_run_at` has passed |
| `search-index` | `INDEXER_INTERVAL_MINUTES` (5) | embed new and changed records |
| `housekeeping` | 6 h | prune job runs older than `JOB_HISTORY_DAYS` |

A job that did something, or failed, is saved in `job_runs`; idle ticks are
not. A failed job is retried in place (`JOB_MAX_ATTEMPTS`, waiting
`JOB_RETRY_BASE_SECONDS` × 1, 3, 9...). Automations retry differently: a
failed run moves `next_run_at` forward by the same backoff so other work is not
held up, and after the last attempt the failure goes to the inbox and the
automation returns to its schedule.

**Reminders.** The planner keeps one automatic reminder per open task due, and
per event occurrence, inside a 48 h window (unique on record + occurrence, so
re-planning is idempotent and a cancelled one stays cancelled). Moving a due
time or start drops the old reminder and plans a new one. Just before firing,
an automatic reminder is checked again (task still open, occurrence still
real, not more than 10 minutes late); otherwise it is cancelled silently.
Custom reminders are audited in the activity log as `reminder` entries.

**Approvals.** `ToolContext.hold_writes` is set for unattended runs
(`ASSISTANT_APPROVAL=unattended`) or always. A held write is first run inside
a savepoint that is always rolled back, so bad arguments come back to the
model as errors exactly as in normal use; then the validated arguments are
stored as an `Approval` with an inbox item. Approving runs the same tool
through the same registry, audited as the assistant; if the record changed
meanwhile (deleted, say) the approval is marked `failed` with the reason.

**Inbox.** Notifications are rows with a status (unread, read, dismissed) and
an optional `snoozed_until`: a snoozed item is hidden until then and comes
back unread, with no job needed.

## Integrations (Phase 7)

An `integrations` row is one connection: a Google account or an MCP server.
Safe settings are in `config` (chosen calendars, MCP tool switches), sync
bookmarks in `state` (Calendar sync tokens, time of the last mail import), and
credentials in `secret`, a Fernet token keyed from `INTEGRATION_SECRET_KEY`.
Credentials are decrypted only in the backend/worker at the moment of use and
never appear in API responses, the activity log or the model's context.

**Google sign-in** is OAuth 2.0 with PKCE and `access_type=offline`. The
backend builds the consent URL and keeps the PKCE verifier (encrypted) and the
`state` on the pending row. Google redirects to the frontend route
`/integrations/google/callback`, which hands code + state to
`POST /api/integrations/google/callback`; the backend exchanges them, so tokens
never reach the browser. The same endpoint accepts the whole redirected URL
pasted by the user, for browsers that cannot load the callback. Access tokens
are refreshed with the refresh token; when Google refuses it the connection
becomes `needs_auth`, stops syncing and posts an Inbox item.

**Sync** is a worker job (`integrations`, every tick) that picks connections
whose `next_sync_at` has passed, one transaction each; failures are retried
with the usual backoff and recorded in `job_runs` (with `integration_id`).
Calendar uses Google's incremental sync tokens (410 Gone restarts a full
sync). Each imported record points at a `sources` row (`google:<calendar>:<event>`
or `gmail:<message>`) whose metadata names the integration; that is how
updates and deletions find their copy and how a connection's imports are
counted or removed. Imports are written through the normal services as
`Actor.integration`, so they are validated and audited like anything else.

**Assistant tools** are no longer a fixed list: `ToolRegistry.load()` adds,
per message, Gmail's `search_email`/`read_email` and every MCP tool the user
switched on (`mcp_<server>_<tool>`, with the server's own JSON Schema). MCP
tools are `external`: when held for approval they are not dry-run (that would
already act), and approving runs them through the same registry. Results from
mail and MCP are capped and labelled as untrusted information.

## Health and fitness

The feature is called Health in the UI and `fitness` in the code, because
`health` is the system status API.

* `body_metrics` (what is measured) and `body_measurements` (one value per
  metric per day, replaced when logged again; the old value is in the activity
  log). `exercises`, `workouts` and `workout_sets` hold training. The migration
  adds starter metrics and exercises. They can be hidden but not deleted, so
  history always has a name.
* `services/fitness_insights.py` calculates the trend, last workout and usual
  training days (`GET /api/fitness/overview`), used by Today and by the
  assistant's context. `agent/fitness_tools.py` holds the four assistant tools.
  The log tools write the resolved date and unit back into their arguments, so
  a call approved days later still logs the right day.
* Values are stored in kg, cm, metres and seconds. The unit choice is a display
  setting in `app_state`, converted only in `frontend/src/lib/fitness.ts`. A
  number that was not edited is never converted back, so saving a set in lb
  does not shift a weight stored in kg.
* Which numbers a set may hold depends on the exercise's kind (`strength`,
  `cardio`, `timed`), checked in the service.
* Repeating a workout copies its sets with `done = false`. Only done sets count
  in histories, bests and "last time".
* These tables have their own service (`services/fitness.py`), not the generic
  entity service: they are not linkable entities and are not in the search index.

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
   background work (Phase 6). The Phase 4 agent is a plain loop of about a
   hundred lines; LangGraph is worth its weight once approvals (interrupts),
   checkpoints and background runs arrive in Phase 6, and the tool registry
   and stored transcripts carry over unchanged.
5. **Health checks never raise and never block startup.** The API always comes
   up and reports what is wrong instead of crash-looping.
6. **Server-side data fetching in the frontend.** Keeps the backend off the
   public network path and avoids CORS for the dashboard. CORS is still
   configured (`CORS_ORIGINS`) for future browser-side calls.
7. **Foreign keys for structure, one links table for everything else.** A
   join table per pair of entity types would be stricter but multiplies
   tables and code for every new relationship; a single typed link table lets
   the assistant record "this came from that" between any two records. The
   cost is that link endpoints are checked in the service layer, not by the
   database.
8. **Provenance as a first-class table.** A source is recorded once and
   referenced by everything extracted from it, with the exact excerpt, so any
   fact can be traced back and re-imports do not duplicate.
9. **Audit log written by the service layer, in the same transaction.** Not
   database triggers: the service knows who the actor is and can describe the
   change; keeping it in one transaction means a change and its log entry
   either both happen or neither does.
10. **String enums with CHECK constraints** instead of native Postgres enums,
    because adding a value to a native enum cannot be done inside a
    transaction on older servers and cannot be removed at all.
11. **Hard deletes, with history kept in the activity log.** Archiving is a
    status (`archived`) where it is meaningful. A deleted record's final
    values remain in its `deleted` activity entry.
12. **Hybrid search with reciprocal rank fusion, exact vector scan.** Keyword
    matching catches names and ids that embeddings blur; embeddings catch
    meaning. RRF merges the two without tuning weights. Exact scans avoid
    fixing a vector dimension in the schema; an ANN index can follow once a
    model is settled.
13. **Index on the way in, and in the background.** Each search embeds a
    bounded batch of waiting records first, so new records are findable at
    once; since Phase 6 the worker also indexes everything every few minutes.
14. **Approvals as stored pending actions, plus a graph interrupt.** A held
    action is a row with a tool name and validated arguments; approving
    replays it through the tool registry. Since Phase 8 the assistant loop
    is a LangGraph graph (`agent -> tools -> agent`, and `wait` when changes
    are pending). The run pauses at `wait`, and the worker resumes it once
    every approval it proposed is decided, so multi-step requests continue.
    Checkpoints are stored by our own saver (`app/agent/checkpoint.py`) in
    the app's database through the request's session, so graph state and
    the approvals it refers to commit together. LangGraph's own Postgres
    saver would use separate psycopg connections.
16. **Intelligence by rules, words by the model.** Prioritisation,
    relationship health and follow-up detection are plain rules over the
    data, with a reason for every point. They are fast, explainable and
    independent of model quality. The model only writes the briefing
    summary and finds promises in email, and both are optional. Suggestions
    are stored with a stable dedupe key, so detection can run any number of
    times, and nothing is created until the user accepts.
15. **One worker process with a database lock** rather than a job queue:
    APScheduler in-process, PostgreSQL as the only state. Enough for a
    single user; Redis/Celery can come later if ever needed.

## Not yet in place (by design)

* Authentication. The stack binds to localhost only. Auth is required before
  exposing it on a network.
* Streaming assistant replies.
* Notifications outside the app (email, push), and writing back to Google Calendar.
* Editing a single occurrence of a repeating event.
* Event-based triggers for automations; see the Phase 6 known gaps in the roadmap.

Database backups: `make backup` writes a `pg_dump` to `backups/`; `make
restore FILE=...` restores one (see the README).
