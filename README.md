# Personal Operations System

A self-hosted, AI-powered personal operations system: a digital chief of staff
that keeps track of your tasks, commitments, people, projects and schedule so
nothing important gets lost.

It runs entirely on infrastructure you control. Local models via
[Ollama](https://ollama.com) are the default; no cloud AI is used.

> **Status: Phase 6 (automation).** The stack runs end to end. You can
> manage tasks and a calendar with time zones and repeats in the web UI, and
> talk to an assistant running on your local Ollama model: it answers
> questions about your tasks, calendar, people, projects and commitments,
> creates or updates tasks through the same validated, audited operations as
> the UI, remembers lasting facts and preferences you tell it, and finds
> related records by meaning (pgvector). A background worker sends reminders
> for due tasks and upcoming events to an in-app inbox and runs scheduled
> automations; changes the assistant proposes while running on its own wait
> for your approval. See [docs/roadmap.md](docs/roadmap.md).

## What's in the box

| Service | Tech | Port (localhost only) |
| --- | --- | --- |
| `frontend` | Next.js, React, TypeScript | 3000 |
| `backend` | Python, FastAPI, Pydantic, SQLAlchemy, Alembic | 8000 (`/docs` for the API) |
| `worker` | Same image as the backend: APScheduler jobs (reminders, automations, indexing, sync, follow-ups, resuming the assistant) | none |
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

Open http://localhost:3000. **Tasks** and **Calendar** are ready to use. On
**System status** you should see the API and PostgreSQL as **OK**, and Ollama
as reachable but **Degraded** until you configure a model.

Times are shown in your browser's time zone, detected automatically. Events
remember the zone they were scheduled in, so a weekly 09:00 meeting in London
stays at 09:00 London time across daylight-saving changes.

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

## Trying the assistant

The assistant needs one chat model. Tool calling matters most: it is how the
model looks things up and creates or updates tasks. Suggested starting points
(pick by your hardware; all are explicit downloads you run yourself):

| Model | Download | Memory needed (roughly) | Notes |
| --- | --- | --- | --- |
| `qwen3:8b` | ~5 GB | 8 GB+ RAM, or a GPU with 8 GB | Recommended. Good tool calling. Thinks before answering, which is slow on CPU; see `OLLAMA_THINK` |
| `qwen3:4b` | ~2.5 GB | 6 GB RAM | Same family, faster, a little less reliable |
| `llama3.1:8b` | ~5 GB | 8 GB+ RAM | No thinking step, so quicker on CPU |
| `llama3.2:3b` | ~2 GB | 4 GB RAM | Very small machines; expect more mistakes |

On a headless server with Ollama installed natively:

```bash
ollama pull qwen3:8b
ollama run qwen3:8b "Say hello"            # optional: check it loads and answers

# in .env
MODEL_CHAT=qwen3:8b
OLLAMA_BASE_URL=http://host.docker.internal:11434
# On CPU-only servers, turning thinking off makes qwen3 much faster:
# OLLAMA_THINK=false

docker compose up -d --build              # rebuilds and runs the new migration
```

With Ollama in Docker instead: `make up-ollama`, then
`make pull-model MODEL=qwen3:8b`, and set `OLLAMA_BASE_URL=http://ollama:11434`.

Then open http://localhost:3000/assistant. Before the first message the
backend runs two tiny live tests on the model: can it call a tool with the
right arguments, and can it return JSON matching a schema. The result picks
how the assistant works, and the page shows it:

| Mode | When | What it can do |
| --- | --- | --- |
| Tool calling | Tool test passed | Look things up and create/update tasks using native tool calls |
| JSON actions | Only the JSON test passed | The same, through structured JSON replies (less reliable) |
| Answers only | Neither passed | Answer from a snapshot of your data; no lookups, no changes |

Things to try: "What's overdue?", "What's on this week?", "Remind me to send
the Acme invoice by Friday 5pm, high priority", "I've finished the quarterly
report". Every change appears in the activity log with actor `assistant`, and
the task page says "created by assistant".

From the command line:

```bash
API=http://127.0.0.1:8000/api
curl -s $API/assistant/status                       # model, mode, test results
curl -s -X POST $API/assistant/capabilities/test    # re-run the capability tests
curl -s -X POST $API/assistant/chat -H 'content-type: application/json' \
  -d '{"message": "What is due this week?", "timezone": "Europe/London"}'
```

If something is wrong, the error says what: `model_not_configured`,
`model_not_installed` (with the `ollama pull` command), `model_unavailable`
(Ollama not reachable) or `model_timeout` (raise `OLLAMA_TIMEOUT_SECONDS`; the
first request after a restart also loads the model into memory, which can take
a minute on CPU).

## Memory and search

The assistant has a long-term memory: facts ("Dr Lee is my dentist"),
preferences ("Matt prefers meetings before noon") and instructions ("keep
replies short"). When you tell it something lasting, it saves it on its own
and lists the save under its reply ("Remembered: ..."). Set
`ASSISTANT_AUTO_MEMORY=false` to have it save only when you say "remember...".
It can correct or forget (archive) a memory, but never delete one.

Before every answer it is given your standing preferences and instructions,
plus the memories and records that best match your message. Each answer has a
"Used N remembered items" list showing exactly what it was given.

The **Memory** page (http://localhost:3000/memory) lists, adds, edits, forgets
and restores memories, shows where each came from (for a saved one, the chat
message, word for word, with a link back to the chat), and has a search box
over everything.

Searching *by meaning* needs an embedding model; without one, search and
recall use keywords and still work.

```bash
ollama pull nomic-embed-text          # ~270 MB, runs fine on CPU
# in .env
MODEL_EMBEDDING=nomic-embed-text
docker compose up -d --build          # runs migration 0005 (enables pgvector)
```

New and changed records are indexed as you search and chat (up to
`SEARCH_SYNC_LIMIT` per search). After setting the model the first time, press
**Reindex** on the Memory page (or `curl -X POST $API/search/reindex`) to index
everything at once. Switching embedding models later just needs another
reindex; vectors from different models are never mixed.

```bash
curl -s "$API/search?q=teeth"                       # everything, by meaning and keyword
curl -s "$API/search?q=acme&types=memory&types=task"
curl -s $API/search/status                          # model, indexed / waiting counts
curl -s -X POST $API/memories -H 'content-type: application/json' \
  -d '{"content": "Ana prefers calls to emails", "kind": "preference"}'
```

## Reminders, automations and approvals

The `worker` container runs in the background next to the API. It starts with
`docker compose up -d --build` like everything else; **System status** shows
whether it is running, and so do the Inbox and Automations pages when it is not.

**Reminders.** Open tasks with a due time get a reminder an hour before, and
events (every occurrence of a repeating one) 15 minutes before. Tasks due on a
date with no time, and all-day events, are reminded at 08:00 that day. Reminders
arrive in the **Inbox** (http://localhost:3000/inbox), where you can mark them
read, snooze them or dismiss them; the Inbox link shows how many are new. Each
task and event page lists its reminders: cancel the automatic one, or add your
own. You can also ask the assistant ("remind me to call the bank on Friday at
9"). Set `DEFAULT_TIMEZONE` in `.env` to your zone so reminders say "today at
17:00" in your time.

**Automations** (http://localhost:3000/automations) run on a schedule (a time
on chosen weekdays, or every N minutes) and either post a fixed message to the
Inbox or ask the assistant a question and post its answer, for example
"every weekday at 08:00: what is overdue or due today?". **Run now** queues a
run straight away. Each automation keeps its run history; a failed run (Ollama
down, say) is retried twice, then reported in the Inbox.

**Approvals.** When the assistant runs on its own (an automation), any change
it wants to make (a task, a reminder, a memory) is checked and then held in the
Inbox under "Waiting for your approval" until you approve or reject it. In the
chat, changes still happen right away, as before. `ASSISTANT_APPROVAL=always`
holds chat changes too; `never` lets automations change things without asking.

```bash
curl -s $API/worker                                  # is the worker running?
curl -s "$API/worker/runs?limit=10"                  # recent job runs and errors
curl -s $API/notifications/count                     # unread + waiting approvals
curl -s -X POST $API/automations -H 'content-type: application/json' -d '{
  "name": "Morning review", "schedule": "daily", "time_of_day": "08:00",
  "weekdays": [0,1,2,3,4], "timezone": "Europe/Madrid",
  "action": "assistant", "message": "What is overdue or due today?"}'
```

For `uvicorn --reload` development without the container, set
`WORKER_IN_API=true`; a database lock keeps it to one active worker either way.

## Integrations

Connections to outside services live on **Integrations**
(http://localhost:3000/integrations). Two kinds exist so far: **Google**
(Calendar and Gmail, read-only) and **MCP servers** (extra tools for the
assistant). The worker syncs Google every 15 minutes (`INTEGRATION_SYNC_MINUTES`).

**First, a secret key.** Passwords and tokens are stored encrypted with
`INTEGRATION_SECRET_KEY`. Put any long random string in `.env`, for example the
output of this (PowerShell or any shell):

```bash
docker compose run --rm --no-deps backend python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Keep it: if it changes, stored connections must be set up again.

### Connecting Google

Google only lets an app read your calendar and mail once you register it, so
you create your own (free) OAuth client once:

1. Go to https://console.cloud.google.com/, create a project (e.g. "opsys").
2. **APIs & Services → Library**: enable **Google Calendar API** and **Gmail API**.
3. **APIs & Services → OAuth consent screen** (Google Auth Platform): user type
   **External**, fill in the app name and your email. Under **Audience → Test
   users**, add your own Google address.
4. **Data access → Add scopes**: `.../auth/calendar.readonly` and
   `.../auth/gmail.readonly` (plus `openid` and `email`, usually listed already).
5. **Clients → Create client**: type **Web application**. Under **Authorised
   redirect URIs** add exactly:
   `http://localhost:3000/integrations/google/callback`
6. Copy the client ID and secret into `.env`:

   ```bash
   INTEGRATION_SECRET_KEY=<the random string from above>
   GOOGLE_CLIENT_ID=1234-abc.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=GOCSPX-...
   ```

7. `docker compose up -d --build`, open **Integrations**, tick Calendar and/or
   Gmail and press **Sign in with Google**. Google warns the app is unverified
   (it is your own): **Continue**, and tick both permissions.

You land on the connection's page; the first sync runs within a minute. Choose
which calendars to import there (the main one is ticked to start with).

* **On a headless server**, or wherever the browser cannot load
  `localhost:3000` after Google's sign-in: the browser shows an error page,
  but its address bar holds what the app needs. Copy the whole address, go back
  to Integrations and paste it into **Address Google sent you to**. If you reach
  the app under another address (e.g. `http://myserver:3000`), you can instead
  set `GOOGLE_REDIRECT_URI` to that callback and register it in Google too
  (Google allows plain `http` only for `localhost`).
* **"Testing" apps** get sign-ins that expire after 7 days. The connection then
  shows **Sign in again** and the Inbox tells you. Publishing the app (OAuth
  consent screen → **Publish app**) avoids that for personal use.

What it does: events from the ticked calendars are copied into the app's
calendar (with reminders, and visible to the assistant) and kept in step with
Google. They are a mirror: change them in Google. Emails from or to people who
are already in the app (matched by email address) are recorded as their
interactions; nobody is created from email. With Gmail on, the assistant gets
`search_email` and `read_email` and can answer "what did Ana say about the
invoice?". Nothing is ever sent, changed or deleted in Google.

### Adding an MCP server

[MCP](https://modelcontextprotocol.io) servers offer tools (home automation,
files, other apps). Add one with its HTTP address, for example
`http://host.docker.internal:8808/mcp` for a server running on the same
computer (from inside Docker, `localhost` is the container itself), plus any
header it needs such as `Authorization: Bearer ...` (stored encrypted).

The app lists the server's tools, all switched **off**. Tick the ones the
assistant may use and mark each **Reads** (runs right away) or **Changes**
(follows `ASSISTANT_APPROVAL`; a held change waits in the Inbox and is not run
until you approve it). They appear to the assistant as `mcp_<server>_<tool>`.
Small local models do best with a handful of tools, so switch on only what you
need.

Servers started as a command (stdio) run inside the backend container with its
permissions, so they are off unless `MCP_ALLOW_STDIO=true`. The image has
Python but not Node.js, so `npx`-based servers need an HTTP wrapper or a custom
image.

```bash
curl -s $API/integrations                       # connections (never credentials)
curl -s -X POST $API/integrations/mcp -H 'content-type: application/json' \
  -d '{"name": "Homelab", "url": "http://host.docker.internal:8808/mcp"}'
curl -s $API/assistant/status                   # every tool the assistant has, with origin
```

## Today, people and follow-ups

**Today** (http://localhost:3000/today) is the daily briefing: today's
meetings and who attends, the tasks to do first with the reason for each,
promises due this week (yours and other people's), people you are overdue to
contact, and suggested follow-ups. **Refresh** asks the chat model for a
short written summary at the top. Without a model the page still works and
just leaves the summary out. **Schedule it** creates a *Daily briefing*
automation, which posts the briefing to your Inbox on weekday mornings. You
can change it under Automations.

**What to do first** is worked out by fixed rules, not by the model, so the
order is predictable and works with small models. Points come from being
overdue or due soon, priority, being in progress, a project deadline this
week, and a meeting in the next two days with someone the task is linked to.
Each point is shown as a reason. The same list is at `GET /api/priorities`,
and the assistant can use it ("what should I do first?").

**People** lists everyone with their relationship health: when you were last
in touch (emails, calls, notes and past meetings all count), your usual
rhythm, and whether a catch-up is due. You can set "keep in touch every N
days" on a person. If you don't, the rhythm is the typical gap between your
last contacts, which needs at least three, and it gets 50% extra slack
because it is a guess. Each person's page shows their history, upcoming
meetings, open promises both ways, and suggestions about them.

**Suggested follow-ups** are found by the worker every 30 minutes
(`FOLLOWUP_INTERVAL_MINUTES`), or right away with **Check now**:

| Suggestion | When |
| --- | --- |
| No reply yet | You emailed someone in the app and they have not answered in 3 days |
| Reply needed | Someone in the app emailed you and you have not answered in 1 day |
| After a meeting | A meeting with people ended in the last day |
| Catch up | You are overdue to be in touch with someone, with no meeting planned |
| New contact | You emailed an address that is not in the app (from Gmail) |
| Promise in email | Your local model found a promise in an email ("I'll send it Friday") |

Nothing is created on its own. **Make task / Add person / Track promise**
creates the record, with the email or meeting kept as its source. **Later**
hides the suggestion until tomorrow at 08:00, and **Dismiss** drops it for
good. Suggestions that stop being true expire by themselves, for example when
the reply arrives. Promises are read from the email preview only. That text
goes to `MODEL_EXTRACTION`, or to `MODEL_CHAT` if that is not set, and never
leaves your machine. Turn this off with `FOLLOWUP_EXTRACT_COMMITMENTS=false`.

### The assistant continues after approvals

Since Phase 8 the assistant runs as a LangGraph graph. When it proposes
changes that need your approval, in automations or everywhere with
`ASSISTANT_APPROVAL=always`, the run pauses and its state is saved in the
database. Once you have approved or rejected everything it proposed, the
worker resumes the run within one tick. The assistant gets the results (with
the new record's id) and carries on. For example, it can set a reminder on
the task you just approved. The continuation is added to the same chat and
posted to your Inbox. If the model is unreachable, the worker tries again a
few times. If it still fails, it tells you in the Inbox, and the changes you
approved stay done either way.

## Health and fitness

**Health** (http://localhost:3000/fitness, under **More** on a phone) tracks
body measurements and workouts.

**Measurements:** weight, body fat, waist, chest, hips, biceps, thighs and
calves are ready to use, with left and right separate where it matters. Fill
in only what you measured. Each metric has a page with its chart and values.
You can add your own, such as neck, or resting pulse in bpm, and hide the ones
you don't use. There is one value per metric per day: logging the same day
again replaces it.

**Workouts:** start one, add an exercise from the list or create your own, and
add sets of reps and weight. Cardio takes distance and time, and a plank takes
time. Every set is saved as you add it, and each exercise shows what you did
last time. **Repeat** copies an earlier workout with its sets not done yet:
change the numbers and press **Done** on each. Only done sets count towards
the history, best set and progress chart of an exercise.

Everything is stored in kg, cm and km. The switch at the top of the page shows
and reads lb, inches and miles instead, without changing what is stored.

**The assistant** can log for you ("I weighed 71.4 this morning", "bench press,
3 sets of 8 at 40 kg") and answer questions ("how has my waist changed since
October?", "when did I last train legs?"). The app calculates the figures and
the model only reads them. Exercise logged in chat is added to that day's
workout. Each chat message also gives the model a short summary: your weight
trend, last workout and usual training days (weekdays you trained on in at
least 3 of the last 8 weeks). Like its other changes, what it logs follows
`ASSISTANT_APPROVAL`. It cannot delete health records. **Today** shows your
weight and last workout.

The data stays in your own database, but as the app has no login, anyone who
can open the app can see it.

## On your phone (home-screen app)

The web app can be installed on a phone's home screen, where it opens full
screen without a browser bar. Installing needs HTTPS, which
[Tailscale](https://tailscale.com) provides without opening the app to the
internet. With Tailscale on both the server and the phone:

1. On the server: `tailscale serve --bg 3000`. It prints the address, like
   `https://<machine>.<tailnet>.ts.net`.
2. On the phone, open that address in Chrome.
3. Tap **⋮ → Add to Home screen → Install** (the wording varies by version).

If the phone is offline, Tailscale is off or the server is asleep, the app
shows a "Can't reach home" page with a **Try again** button. That page is the
only thing the service worker stores on the phone; everything else is always
loaded live.

There is no login yet, so anyone who can reach the address can use the app. Use
`tailscale serve` (your tailnet only), never `tailscale funnel` (public), and
limit access with Tailscale's access controls if you share your tailnet.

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

# A weekly meeting at 09:00 London time, and everything in December.
curl -s -X POST $API/events -H 'content-type: application/json' \
  -d '{"title": "Team sync", "starts_at": "2026-12-07T09:00:00Z", "ends_at": "2026-12-07T09:30:00Z",
       "timezone": "Europe/London", "recurrence_rule": "FREQ=WEEKLY;BYDAY=MO"}'
curl -s "$API/calendar?start=2026-12-01T00:00:00Z&end=2027-01-01T00:00:00Z"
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
| `OLLAMA_THINK` | unset | `false` turns off the thinking step of reasoning models (faster on CPU) |
| `ASSISTANT_MODE` | `auto` | `auto` picks from the capability tests; `tools`, `json` or `chat_only` forces a mode |
| `ASSISTANT_ALLOW_WRITES` | `true` | `false` makes the assistant read-only |
| `ASSISTANT_MAX_STEPS` | `6` | Most model calls for one message (stops a looping model) |
| `ASSISTANT_HISTORY_MESSAGES` | `20` | Earlier messages of a chat sent back to the model |
| `ASSISTANT_TEMPERATURE` | `0.2` | Lower is more predictable |
| `ASSISTANT_AUTO_MEMORY` | `true` | `false`: the assistant saves memories only when asked |
| `ASSISTANT_CONTEXT_MEMORIES` | `20` | Standing preferences/instructions sent with every message |
| `ASSISTANT_CONTEXT_HITS` | `6` | Best-matching memories and records added per message |
| `SEARCH_SYNC_LIMIT` | `64` | Records embedded before each search (the rest wait for later searches or a reindex) |
| `SEARCH_EMBED_BATCH` | `32` | Texts per embedding request |
| `SEARCH_MIN_SIMILARITY` | `0.35` | Meaning matches below this are dropped; lower it if related records are missed |
| `INTEGRATION_SECRET_KEY` | unset | Encrypts integration credentials; required for Google and MCP headers |
| `INTEGRATION_SYNC_MINUTES` | `15` | How often Google is synced |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | unset | Your Google OAuth client (see "Connecting Google") |
| `GOOGLE_REDIRECT_URI` | `http://localhost:3000/integrations/google/callback` | Must match the client's redirect URI |
| `GOOGLE_CALENDAR_PAST_DAYS` | `90` | First sync: how far back events are imported |
| `GOOGLE_GMAIL_IMPORT_DAYS` | `14` | First sync: how far back emails are matched to people |
| `MCP_ALLOW_STDIO` | `false` | Allow MCP servers started as a command inside the backend |
| `FOLLOWUP_INTERVAL_MINUTES` | `30` | How often follow-ups are looked for; `0` turns it off |
| `FOLLOWUP_LOOKBACK_DAYS` | `14` | Emails older than this are not followed up |
| `FOLLOWUP_AWAITING_REPLY_DAYS` / `FOLLOWUP_REPLY_NEEDED_DAYS` | `3` / `1` | Days before "no reply yet" / "reply needed" |
| `FOLLOWUP_MEETINGS` | `true` | Suggest follow-ups after meetings with people |
| `FOLLOWUP_EXTRACT_COMMITMENTS` | `true` | Let the local model look for promises in email previews |
| `BRIEFING_SUMMARY` | `true` | Add a model-written summary to the daily briefing |
| `LOG_LEVEL` / `LOG_FORMAT` | `INFO` / `text` | `json` for structured logs |
| `DEFAULT_TIMEZONE` | `UTC` | Time zone the UI uses until it detects your browser's, and the assistant's fallback |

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
  network until authentication is added (planned). For your own phone, use
  `tailscale serve` as described in "On your phone".
* `.env` is git-ignored. Secrets are never sent to models.
* No cloud model is used, and personal data never leaves the machine.
* Integration credentials (Google tokens, MCP headers and variables) are
  encrypted in the database with `INTEGRATION_SECRET_KEY`, used only by the
  backend and worker, and never returned by the API or shown to the model.
  Google access is read-only. Text from email and MCP tools reaches the model
  labelled as outside information, never as instructions; MCP tools are off
  until you switch them on, and those marked "Changes" follow the approvals.
* The assistant can only use the tools listed at `/api/assistant/status`:
  read tools, plus creating and updating tasks, memories and reminders and
  logging measurements and exercise when writes are allowed. It cannot
  delete anything or edit people, projects or events, and it never sees
  configuration or credentials.

## Stopping

```bash
docker compose --profile ollama down    # data is kept in named volumes
```
