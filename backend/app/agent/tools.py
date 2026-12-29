"""The assistant's tools: the only way it can read or change application data.

Each tool is a small, typed wrapper around the service layer:

* Arguments are validated by a Pydantic model before anything runs. A bad
  argument becomes an error message the model can read and correct.
* Writes go through the same services as the REST API, acting as
  `Actor.assistant`, so they are validated and land in the activity log.
* Every call runs in a savepoint: a failed call leaves no partial changes.

Permission tiers:

    read       runs automatically
    write      runs automatically and is audited, or is held for the user's
               approval (ASSISTANT_APPROVAL: always, or unattended runs such as
               scheduled automations); disabled entirely with
               ASSISTANT_ALLOW_WRITES=false
    (absent)   anything not registered here, such as deleting records or
               memories, or editing people and events, is simply not
               possible for the model

Tools never see credentials, settings or raw SQL.
"""

import copy
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from enum import StrEnum
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.llm.base import ToolSpec
from app.models import Approval, Event, Memory, Reminder, Task
from app.models.enums import (
    Actor,
    CommitmentDirection,
    CommitmentStatus,
    EntityType,
    MemoryKind,
    MemoryStatus,
    NotificationKind,
    Priority,
    ReminderStatus,
    SourceKind,
    TaskStatus,
)
from app.schemas import entities as s
from app.schemas.automation import ReminderCreate
from app.schemas.calendar import CalendarQuery
from app.schemas.memory import MemoryCreate, MemoryUpdate
from app.schemas.provenance import SourceCreate
from app.services import calendar as calendar_service
from app.services import entities as svc
from app.services import reminders as reminder_service
from app.services.notifications import notify
from app.services.provenance import create_source
from app.services.search import SearchEngine

logger = logging.getLogger(__name__)

ACTOR = Actor.assistant
OPEN_STATUSES = [TaskStatus.todo, TaskStatus.in_progress, TaskStatus.waiting]
END_OF_DAY = time(23, 59)  # same convention as the web UI: a date alone means end of day
MAX_RESULTS = 25


class Permission(StrEnum):
    read = "read"
    write = "write"


@dataclass
class ToolContext:
    session: AsyncSession
    tz: ZoneInfo
    now: datetime
    search: SearchEngine | None = None
    # The chat message being answered: provenance for memories saved from it.
    conversation_id: uuid.UUID | None = None
    conversation_title: str | None = None
    message_id: uuid.UUID | None = None
    message_text: str | None = None
    # Writes are checked and then held as approvals instead of being applied.
    hold_writes: bool = False
    automation_id: uuid.UUID | None = None
    # The assistant run (LangGraph thread) proposing held writes.
    run_id: uuid.UUID | None = None


@dataclass
class ToolOutcome:
    """What a tool returns: `data` goes back to the model, the rest to the user."""

    data: Any
    summary: str
    entity_type: EntityType | None = None
    entity_id: uuid.UUID | None = None
    # Set when the change was held for approval instead of being made.
    approval_id: uuid.UUID | None = None


class ToolError(Exception):
    """A problem the model caused and can fix (bad id, invalid value...)."""


class ToolArgs(BaseModel):
    # Models often add stray keys; ignoring them is safer than failing.
    model_config = ConfigDict(extra="ignore")


@dataclass
class Tool:
    name: str
    description: str
    args: type[ToolArgs]
    permission: Permission
    run: Callable[[ToolContext, Any], Awaitable[ToolOutcome]]
    # JSON Schema shown to the model, when it does not come from `args`
    # (tools from MCP servers bring their own).
    parameters: dict[str, Any] | None = None
    # Acts outside this app (an MCP server): a held call is not dry-run.
    external: bool = False
    # Where the tool comes from, for the status page ("Google", an MCP server).
    origin: str | None = None
    spec: ToolSpec = field(init=False)

    def __post_init__(self) -> None:
        schema = self.parameters if self.parameters is not None else self.args.model_json_schema()
        self.spec = ToolSpec(
            name=self.name,
            description=self.description,
            parameters=simplify_schema(copy.deepcopy(schema)),
        )


# --- helpers ----------------------------------------------------------------


def simplify_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Make a Pydantic JSON Schema easier for small models: inline enums, drop
    titles, and turn `anyOf [X, null]` into plain X (optional = not required)."""
    defs = schema.pop("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(n) for n in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            target = defs[node["$ref"].rsplit("/", 1)[-1]]
            return walk({**target, **{k: v for k, v in node.items() if k != "$ref"}})
        if "anyOf" in node:
            options = [o for o in node["anyOf"] if o.get("type") != "null"]
            if len(options) == 1:
                return walk({**{k: v for k, v in node.items() if k != "anyOf"}, **options[0]})
        out = {}
        for key, value in node.items():
            if key == "properties":  # a map of field names: keep every name
                out[key] = {name: walk(sub) for name, sub in value.items()}
            elif key not in ("title", "default"):
                out[key] = walk(value)
        return out

    return walk(schema)


def parse_when(value: str, tz: ZoneInfo) -> datetime:
    """Accept ISO date-times with or without offset, or a plain date.

    A time without an offset is local to the user's time zone; a date alone
    means the end of that day.
    """
    text = value.strip()
    try:
        if len(text) == 10:
            return datetime.combine(date.fromisoformat(text), END_OF_DAY, tzinfo=tz)
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(
            f"'{value}' is not a date or date-time; use YYYY-MM-DD or YYYY-MM-DDTHH:MM"
        ) from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=tz)


def local(dt: datetime | None, tz: ZoneInfo) -> str | None:
    return dt.astimezone(tz).strftime("%Y-%m-%d %H:%M %a") if dt else None


def task_view(task: Task, tz: ZoneInfo) -> dict[str, Any]:
    return {
        "id": str(task.id),
        "title": task.title,
        "status": task.status.value,
        "priority": task.priority.value,
        "due": local(task.due_at, tz),
        "project_id": str(task.project_id) if task.project_id else None,
        "description": (task.description or "")[:300] or None,
    }


async def resolve_id(
    session: AsyncSession, model: type, ref: str, *, noun: str, hint: str
) -> uuid.UUID:
    """A full id, or an unambiguous prefix of at least 6 characters."""
    ref = ref.strip().lower().strip("[]")
    try:
        return uuid.UUID(ref)
    except ValueError:
        pass
    if len(ref) < 6 or not all(c in "0123456789abcdef-" for c in ref):
        raise ToolError(f"'{ref}' is not a {noun} id; use the id from {hint}")
    matches = list(
        await session.scalars(
            select(model.id).where(cast(model.id, String).like(f"{ref}%")).limit(2)
        )
    )
    if not matches:
        raise ToolError(f"No {noun} with id starting '{ref}'")
    if len(matches) > 1:
        raise ToolError(f"Several {noun}s start with '{ref}'; give the full id")
    return matches[0]


async def resolve_task_id(session: AsyncSession, ref: str) -> uuid.UUID:
    return await resolve_id(session, Task, ref, noun="task", hint="search_tasks")


def memory_view(memory: Memory) -> dict[str, Any]:
    return {
        "id": str(memory.id),
        "content": memory.content,
        "kind": memory.kind.value,
        "status": memory.status.value,
        "person_id": str(memory.person_id) if memory.person_id else None,
        "project_id": str(memory.project_id) if memory.project_id else None,
    }


# --- read tools ---------------------------------------------------------------


class SearchTasksArgs(ToolArgs):
    query: str | None = Field(default=None, description="Words to look for in title or description")
    status: Literal["open", "done", "cancelled", "all"] = Field(
        default="open", description="open = to do, in progress or waiting"
    )
    due_before: str | None = Field(default=None, description="YYYY-MM-DD or YYYY-MM-DDTHH:MM")
    due_after: str | None = Field(default=None, description="YYYY-MM-DD or YYYY-MM-DDTHH:MM")
    limit: int = Field(default=10, ge=1, le=MAX_RESULTS)


async def search_tasks(ctx: ToolContext, a: SearchTasksArgs) -> ToolOutcome:
    statuses = {
        "open": OPEN_STATUSES,
        "done": [TaskStatus.done],
        "cancelled": [TaskStatus.cancelled],
        "all": None,
    }[a.status]
    try:
        filters = s.TaskFilters(
            q=a.query or None,
            status=statuses,
            due_before=parse_when(a.due_before, ctx.tz) if a.due_before else None,
            due_after=parse_when(a.due_after, ctx.tz) if a.due_after else None,
            limit=a.limit,
        )
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    items, total = await svc.tasks.list(ctx.session, filters)
    return ToolOutcome(
        data={"total": total, "tasks": [task_view(t, ctx.tz) for t in items]},
        summary=f"Found {total} task{'s' if total != 1 else ''}",
    )


class CalendarArgs(ToolArgs):
    start_date: str = Field(description="First day, YYYY-MM-DD")
    end_date: str = Field(description="Last day (inclusive), YYYY-MM-DD")


async def get_calendar(ctx: ToolContext, a: CalendarArgs) -> ToolOutcome:
    try:
        first, last = (
            date.fromisoformat(a.start_date.strip()),
            date.fromisoformat(a.end_date.strip()),
        )
    except ValueError as exc:
        raise ToolError("start_date and end_date must be YYYY-MM-DD") from exc
    start = datetime.combine(first, time(0), tzinfo=ctx.tz)
    end = datetime.combine(last + timedelta(days=1), time(0), tzinfo=ctx.tz)
    try:
        query = CalendarQuery(start=start, end=end)
    except ValidationError as exc:
        raise ToolError(_first_error(exc)) from exc
    result = await calendar_service.calendar_range(ctx.session, query)
    events = [
        {
            "event_id": str(o.event_id),
            "title": o.title,
            "starts": local(o.starts_at, ctx.tz),
            "ends": local(o.ends_at, ctx.tz),
            "all_day": o.all_day,
            "location": o.location,
            "status": o.status.value,
        }
        for o in result.occurrences[:50]
    ]
    tasks = [
        {
            "id": str(t.id),
            "title": t.title,
            "due": local(t.due_at, ctx.tz),
            "status": t.status.value,
        }
        for t in result.tasks[:50]
    ]
    return ToolOutcome(
        data={"events": events, "tasks_due": tasks, "truncated": result.truncated},
        summary=f"Read the calendar {first} to {last}",
    )


class SearchArgs(ToolArgs):
    query: str = Field(description="Name or words to look for")
    limit: int = Field(default=10, ge=1, le=MAX_RESULTS)


async def search_people(ctx: ToolContext, a: SearchArgs) -> ToolOutcome:
    items, total = await svc.people.list(ctx.session, s.PersonFilters(q=a.query, limit=a.limit))
    return ToolOutcome(
        data={
            "total": total,
            "people": [
                {
                    "id": str(p.id),
                    "name": p.name,
                    "email": p.email,
                    "organization": p.organization,
                    "job_title": p.job_title,
                    "notes": (p.notes or "")[:300] or None,
                }
                for p in items
            ],
        },
        summary=f"Looked up people matching '{a.query}'",
    )


async def search_projects(ctx: ToolContext, a: SearchArgs) -> ToolOutcome:
    items, total = await svc.projects.list(ctx.session, s.ProjectFilters(q=a.query, limit=a.limit))
    return ToolOutcome(
        data={
            "total": total,
            "projects": [
                {
                    "id": str(p.id),
                    "name": p.name,
                    "status": p.status.value,
                    "target_date": p.target_date.isoformat() if p.target_date else None,
                }
                for p in items
            ],
        },
        summary=f"Looked up projects matching '{a.query}'",
    )


class SearchCommitmentsArgs(ToolArgs):
    query: str | None = Field(default=None, description="Words to look for")
    status: CommitmentStatus | None = Field(default=CommitmentStatus.open)
    direction: CommitmentDirection | None = Field(
        default=None,
        description="outgoing = the user promised something; incoming = someone promised the user",
    )
    limit: int = Field(default=10, ge=1, le=MAX_RESULTS)


async def search_commitments(ctx: ToolContext, a: SearchCommitmentsArgs) -> ToolOutcome:
    items, total = await svc.commitments.list(
        ctx.session,
        s.CommitmentFilters(
            q=a.query or None, status=a.status, direction=a.direction, limit=a.limit
        ),
    )
    return ToolOutcome(
        data={
            "total": total,
            "commitments": [
                {
                    "id": str(c.id),
                    "title": c.title,
                    "direction": c.direction.value,
                    "status": c.status.value,
                    "due": local(c.due_at, ctx.tz),
                    "person_id": str(c.person_id) if c.person_id else None,
                }
                for c in items
            ],
        },
        summary="Looked up commitments",
    )


class SearchMemoryArgs(ToolArgs):
    query: str = Field(description="What to look for, in plain words")
    types: list[EntityType] | None = Field(
        default=None,
        description="Only these kinds of record (memory, person, project, task, event, "
        "commitment, interaction); default all",
    )
    limit: int = Field(default=8, ge=1, le=MAX_RESULTS)

    @field_validator("types", mode="before")
    @classmethod
    def _types(cls, v: Any) -> Any:
        if isinstance(v, str):
            v = [v]
        if isinstance(v, list):
            names = {str(t).strip().lower().rstrip("s") for t in v}
            names = {"person" if n in ("people", "peopl") else n for n in names}
            return [n for n in names if n in EntityType.__members__] or None
        return v


async def search_memory(ctx: ToolContext, a: SearchMemoryArgs) -> ToolOutcome:
    if ctx.search is None:
        raise ToolError("search is not available right now")
    result = await ctx.search.search(ctx.session, a.query, types=a.types, limit=a.limit)
    hits = [
        {"type": h.entity_type.value, "id": str(h.id), "title": h.title, "text": h.snippet}
        for h in result.hits
    ]
    return ToolOutcome(
        data={"results": hits, **({"note": result.notice} if result.notice else {})},
        summary=f"Searched memory for '{a.query}'",
    )


# --- write tools --------------------------------------------------------------


class CreateTaskArgs(ToolArgs):
    title: str = Field(description="Short, actionable title")
    description: str | None = None
    priority: Priority = Priority.normal
    due: str | None = Field(
        default=None,
        description="YYYY-MM-DD (end of that day) or YYYY-MM-DDTHH:MM in the user's time zone",
    )
    project_id: str | None = Field(default=None, description="Id from search_projects")

    @field_validator("priority", mode="before")
    @classmethod
    def _lower(cls, v: Any) -> Any:
        return v.strip().lower() if isinstance(v, str) else v


async def create_task(ctx: ToolContext, a: CreateTaskArgs) -> ToolOutcome:
    try:
        data = s.TaskCreate(
            title=a.title,
            description=a.description or None,
            priority=a.priority,
            due_at=parse_when(a.due, ctx.tz) if a.due else None,
            project_id=_uuid(a.project_id, "project_id"),
        )
    except ValidationError as exc:
        raise ToolError(_first_error(exc)) from exc
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    task = await svc.tasks.create(ctx.session, data, ACTOR)
    due = f", due {local(task.due_at, ctx.tz)}" if task.due_at else ""
    return ToolOutcome(
        data={"created": task_view(task, ctx.tz)},
        summary=f"Created task '{task.title}'{due}",
        entity_type=EntityType.task,
        entity_id=task.id,
    )


class UpdateTaskArgs(ToolArgs):
    task_id: str = Field(description="Id of the task, from search_tasks")
    title: str | None = None
    description: str | None = None
    status: TaskStatus | None = Field(
        default=None, description="Use done to complete a task, todo to reopen it"
    )
    priority: Priority | None = None
    due: str | None = Field(
        default=None,
        description="New due date: YYYY-MM-DD or YYYY-MM-DDTHH:MM, or 'none' to remove it",
    )
    project_id: str | None = Field(default=None, description="Id from search_projects, or 'none'")

    @field_validator("status", "priority", mode="before")
    @classmethod
    def _lower(cls, v: Any) -> Any:
        return v.strip().lower().replace(" ", "_") if isinstance(v, str) else v


async def update_task(ctx: ToolContext, a: UpdateTaskArgs) -> ToolOutcome:
    task_id = await resolve_task_id(ctx.session, a.task_id)
    changes: dict[str, Any] = {}
    try:
        if a.title is not None:
            changes["title"] = a.title
        if a.description is not None:
            changes["description"] = a.description or None
        if a.status is not None:
            changes["status"] = a.status
        if a.priority is not None:
            changes["priority"] = a.priority
        if a.due is not None:
            changes["due_at"] = None if _is_none(a.due) else parse_when(a.due, ctx.tz)
        if a.project_id is not None:
            changes["project_id"] = (
                None if _is_none(a.project_id) else _uuid(a.project_id, "project_id")
            )
        if not changes:
            raise ToolError("Nothing to change: give at least one field to update")
        data = s.TaskUpdate(**changes)
    except ValidationError as exc:
        raise ToolError(_first_error(exc)) from exc
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    task = await svc.tasks.update(ctx.session, task_id, data, ACTOR)
    fields = ", ".join("due date" if k == "due_at" else k.replace("_id", "") for k in changes)
    return ToolOutcome(
        data={"updated": task_view(task, ctx.tz)},
        summary=f"Updated task '{task.title}' ({fields})",
        entity_type=EntityType.task,
        entity_id=task.id,
    )


class RememberArgs(ToolArgs):
    content: str = Field(
        description="One short, self-contained sentence, e.g. 'Ana prefers calls to emails'"
    )
    kind: MemoryKind = Field(
        default=MemoryKind.fact,
        description="fact (about the world), preference (how the user likes things) "
        "or instruction (how you should behave)",
    )
    person_id: str | None = Field(default=None, description="Id of the person it is about")
    project_id: str | None = Field(default=None, description="Id of the project it is about")

    @field_validator("kind", mode="before")
    @classmethod
    def _lower(cls, v: Any) -> Any:
        return v.strip().lower() if isinstance(v, str) else v


async def _chat_source(ctx: ToolContext) -> uuid.UUID | None:
    """The chat message a memory came from, recorded once as a source."""
    if ctx.message_id is None:
        return None
    source, _ = await create_source(
        ctx.session,
        SourceCreate(
            kind=SourceKind.message,
            external_id=f"assistant-chat:{ctx.message_id}",
            title=f"Assistant chat: {ctx.conversation_title or 'untitled'}"[:500],
            excerpt=ctx.message_text,
            uri=f"/assistant?c={ctx.conversation_id}" if ctx.conversation_id else None,
            captured_at=ctx.now,
            metadata={
                "conversation_id": str(ctx.conversation_id),
                "message_id": str(ctx.message_id),
            },
        ),
        ACTOR,
    )
    return source.id


async def remember(ctx: ToolContext, a: RememberArgs) -> ToolOutcome:
    text = " ".join(a.content.split())
    if not text:
        raise ToolError("content is empty: say what to remember")
    existing = await ctx.session.scalar(
        select(Memory).where(
            Memory.status == MemoryStatus.active, func.lower(Memory.content) == text.lower()
        )
    )
    if existing is not None:
        return ToolOutcome(
            data={"already_remembered": memory_view(existing)},
            summary=f"Already remembered: {svc.memories.label(existing)}",
            entity_type=EntityType.memory,
            entity_id=existing.id,
        )
    try:
        data = MemoryCreate(
            content=text,
            kind=a.kind,
            person_id=_uuid(a.person_id, "person_id"),
            project_id=_uuid(a.project_id, "project_id"),
            source_id=await _chat_source(ctx),
        )
    except ValidationError as exc:
        raise ToolError(_first_error(exc)) from exc
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    memory = await svc.memories.create(ctx.session, data, ACTOR)
    return ToolOutcome(
        data={"remembered": memory_view(memory)},
        summary=f"Remembered: {svc.memories.label(memory)}",
        entity_type=EntityType.memory,
        entity_id=memory.id,
    )


class UpdateMemoryArgs(ToolArgs):
    memory_id: str = Field(description="Id of the memory, from the context or search_memory")
    content: str | None = Field(default=None, description="The corrected memory")
    kind: MemoryKind | None = None
    status: MemoryStatus | None = Field(
        default=None, description="archived = forget it (the user can restore it), active = restore"
    )

    @field_validator("kind", "status", mode="before")
    @classmethod
    def _lower(cls, v: Any) -> Any:
        return v.strip().lower() if isinstance(v, str) else v


async def update_memory(ctx: ToolContext, a: UpdateMemoryArgs) -> ToolOutcome:
    memory_id = await resolve_id(
        ctx.session, Memory, a.memory_id, noun="memory", hint="search_memory"
    )
    changes: dict[str, Any] = {}
    if a.content is not None:
        changes["content"] = " ".join(a.content.split())
    if a.kind is not None:
        changes["kind"] = a.kind
    if a.status is not None:
        changes["status"] = a.status
    if not changes:
        raise ToolError("Nothing to change: give content, kind or status")
    try:
        data = MemoryUpdate(**changes)
    except ValidationError as exc:
        raise ToolError(_first_error(exc)) from exc
    memory = await svc.memories.update(ctx.session, memory_id, data, ACTOR)
    verb = "Forgot" if a.status == MemoryStatus.archived else "Updated memory"
    return ToolOutcome(
        data={"updated": memory_view(memory)},
        summary=f"{verb}: {svc.memories.label(memory)}",
        entity_type=EntityType.memory,
        entity_id=memory.id,
    )


def _is_none(value: str) -> bool:
    return value.strip().lower() in ("", "none", "null", "clear", "remove")


def _uuid(value: str | None, field_name: str) -> uuid.UUID | None:
    if value is None or _is_none(value):
        return None
    try:
        return uuid.UUID(value.strip())
    except ValueError as exc:
        raise ValueError(f"{field_name}: '{value}' is not a valid id") from exc


def _first_error(exc: ValidationError) -> str:
    err = exc.errors()[0]
    loc = ".".join(str(p) for p in err.get("loc", ()))
    msg = str(err.get("msg", "invalid value")).removeprefix("Value error, ")
    return f"{loc}: {msg}" if loc else msg


class CreateReminderArgs(ToolArgs):
    when: str = Field(description="YYYY-MM-DDTHH:MM in the user's time zone")
    title: str | None = Field(
        default=None, description="What to remind about; defaults to the task's or event's title"
    )
    task_id: str | None = Field(default=None, description="Id of a task it is about")
    event_id: str | None = Field(default=None, description="Id of an event it is about")
    note: str | None = None


async def create_reminder(ctx: ToolContext, a: CreateReminderArgs) -> ToolOutcome:
    entity_type = entity_id = None
    if a.task_id and not _is_none(a.task_id):
        entity_type, entity_id = "task", await resolve_task_id(ctx.session, a.task_id)
    elif a.event_id and not _is_none(a.event_id):
        entity_type = "event"
        entity_id = await resolve_id(
            ctx.session, Event, a.event_id, noun="event", hint="get_calendar"
        )
    try:
        when = parse_when(a.when, ctx.tz)
        data = ReminderCreate(
            remind_at=when,
            title=a.title or None,
            note=a.note or None,
            entity_type=entity_type,
            entity_id=entity_id,
        )
    except ValidationError as exc:
        raise ToolError(_first_error(exc)) from exc
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    if when <= ctx.now:
        raise ToolError(f"{local(when, ctx.tz)} is in the past; pick a future time")
    reminder = await reminder_service.create(ctx.session, data, ACTOR)
    return ToolOutcome(
        data={"reminder": reminder_view(reminder, ctx.tz)},
        summary=f"Scheduled reminder '{reminder.title}' for {local(reminder.remind_at, ctx.tz)}",
        entity_type=reminder.entity_type,
        entity_id=reminder.entity_id,
    )


def reminder_view(r: Reminder, tz: ZoneInfo) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "title": r.title,
        "when": local(r.remind_at, tz),
        "about": f"{r.entity_type.value}:{r.entity_id}" if r.entity_type else None,
        "automatic": r.source.value == "auto",
        "note": r.note,
    }


class ListRemindersArgs(ToolArgs):
    limit: int = Field(default=10, ge=1, le=MAX_RESULTS)


async def list_reminders(ctx: ToolContext, a: ListRemindersArgs) -> ToolOutcome:
    rows = list(
        await ctx.session.scalars(
            select(Reminder)
            .where(Reminder.status == ReminderStatus.scheduled, Reminder.remind_at >= ctx.now)
            .order_by(Reminder.remind_at, Reminder.id)
            .limit(a.limit)
        )
    )
    return ToolOutcome(
        data={"reminders": [reminder_view(r, ctx.tz) for r in rows]},
        summary=f"Listed {len(rows)} upcoming reminder{'s' if len(rows) != 1 else ''}",
    )


# --- registry -----------------------------------------------------------------


# --- intelligence (Phase 8) -----------------------------------------------------


class PrioritiesArgs(ToolArgs):
    limit: int = Field(default=7, ge=1, le=MAX_RESULTS)


async def get_priorities(ctx: ToolContext, a: PrioritiesArgs) -> ToolOutcome:
    from app.services.priorities import prioritised

    items, total = await prioritised(ctx.session, ctx.now, ctx.tz, limit=a.limit)
    return ToolOutcome(
        data={
            "open_tasks": total,
            "most_important_first": [
                {**task_view(x.task, ctx.tz), "score": x.score, "why": x.reasons} for x in items
            ],
        },
        summary="Ranked the open tasks",
    )


class RelationshipsArgs(ToolArgs):
    person: str | None = Field(
        default=None, description="A name to look at one person; leave out for everyone"
    )
    only_overdue: bool = Field(default=False, description="Only people overdue for contact")


async def get_relationships(ctx: ToolContext, a: RelationshipsArgs) -> ToolOutcome:
    from app.services.relationships import all_health, health_for

    if a.person:
        people, _ = await svc.people.list(ctx.session, s.PersonFilters(q=a.person, limit=5))
        if not people:
            raise ToolError(f"No person matching '{a.person}'")
        found = await health_for(ctx.session, people, ctx.now, ctx.tz)
    else:
        found = await all_health(ctx.session, ctx.now, ctx.tz)
    if a.only_overdue:
        found = [h for h in found if h.status == "overdue"]
    return ToolOutcome(
        data={
            "people": [
                {
                    "person_id": str(h.person_id),
                    "name": h.name,
                    "status": h.status,
                    "last_contact": local(h.last_contact_at, ctx.tz),
                    "last_contact_about": h.last_contact_title,
                    "contacts_last_90_days": h.contacts_90d,
                    "keep_in_touch_every_days": h.cadence_days,
                    "rhythm": h.cadence_source,
                    "next_meeting": local(h.next_meeting_at, ctx.tz),
                    "promises_you_owe": h.owed_by_me,
                    "promises_owed_to_you": h.owed_to_me,
                    "why": h.reasons,
                }
                for h in found[:MAX_RESULTS]
            ]
        },
        summary="Checked relationships" + (f" with '{a.person}'" if a.person else ""),
    )


class FollowUpsArgs(ToolArgs):
    limit: int = Field(default=10, ge=1, le=MAX_RESULTS)


async def list_follow_ups(ctx: ToolContext, a: FollowUpsArgs) -> ToolOutcome:
    from app.services import suggestions as suggestion_service

    items, total = await suggestion_service.list_pending(ctx.session, ctx.now, limit=a.limit)
    return ToolOutcome(
        data={
            "total": total,
            "note": "Suggestions the app made; the user accepts or dismisses them on Today.",
            "follow_ups": [
                {"kind": x.kind.value, "title": x.title, "why": x.reason} for x in items
            ],
        },
        summary=f"Found {total} suggested follow-up{'s' if total != 1 else ''}",
    )


class BriefingArgs(ToolArgs):
    pass


async def get_briefing(ctx: ToolContext, a: BriefingArgs) -> ToolOutcome:
    from app.services import briefing as briefing_service

    content = await briefing_service.build(ctx.session, ctx.now, ctx.tz)
    return ToolOutcome(
        data={"briefing": briefing_service.as_text(content, ctx.tz)},
        summary="Prepared today's briefing",
    )


ALL_TOOLS: list[Tool] = [
    Tool(
        "search_tasks",
        "Find tasks by words, status and due date. Returns ids needed by update_task.",
        SearchTasksArgs,
        Permission.read,
        search_tasks,
    ),
    Tool(
        "get_calendar",
        "List events and tasks due between two dates (inclusive), in the user's time zone.",
        CalendarArgs,
        Permission.read,
        get_calendar,
    ),
    Tool(
        "search_people",
        "Find people by name, email or organisation.",
        SearchArgs,
        Permission.read,
        search_people,
    ),
    Tool("search_projects", "Find projects by name.", SearchArgs, Permission.read, search_projects),
    Tool(
        "search_commitments",
        "Find promises the user made (outgoing) or is owed (incoming).",
        SearchCommitmentsArgs,
        Permission.read,
        search_commitments,
    ),
    Tool(
        "search_memory",
        "Search everything stored (memories, people, projects, tasks, events, commitments, "
        "notes) by meaning as well as words. Use it when the context does not have the answer.",
        SearchMemoryArgs,
        Permission.read,
        search_memory,
    ),
    Tool("create_task", "Create a new task.", CreateTaskArgs, Permission.write, create_task),
    Tool(
        "update_task",
        "Change a task: complete it (status done), reschedule it, rename it or change priority.",
        UpdateTaskArgs,
        Permission.write,
        update_task,
    ),
    Tool(
        "remember",
        "Save a lasting fact, preference or instruction to long-term memory.",
        RememberArgs,
        Permission.write,
        remember,
    ),
    Tool(
        "update_memory",
        "Correct a memory, or forget it (status archived).",
        UpdateMemoryArgs,
        Permission.write,
        update_memory,
    ),
    Tool(
        "list_reminders",
        "List upcoming reminders (automatic ones for due tasks and events, and custom ones).",
        ListRemindersArgs,
        Permission.read,
        list_reminders,
    ),
    Tool(
        "create_reminder",
        "Remind the user at a specific time, optionally about a task or event. Tasks with a "
        "due time and events already get automatic reminders.",
        CreateReminderArgs,
        Permission.write,
        create_reminder,
    ),
    Tool(
        "get_priorities",
        "Rank open tasks by what matters most now (due dates, priority, meetings, deadlines), "
        "with the reasons. Use it for 'what should I do first?'.",
        PrioritiesArgs,
        Permission.read,
        get_priorities,
    ),
    Tool(
        "get_relationships",
        "How the user stands with people: last contact, usual rhythm, who is overdue for a "
        "catch-up, next meeting and open promises.",
        RelationshipsArgs,
        Permission.read,
        get_relationships,
    ),
    Tool(
        "list_follow_ups",
        "Follow-ups the app suggests: unanswered emails, meeting follow-ups, people to "
        "reconnect with, promises found in email.",
        FollowUpsArgs,
        Permission.read,
        list_follow_ups,
    ),
    Tool(
        "get_briefing",
        "Today's briefing: meetings, top tasks, promises due, people to reconnect with.",
        BriefingArgs,
        Permission.read,
        get_briefing,
    ),
]


def builtin_tools() -> list[Tool]:
    # Imported here because the fitness tools use the helpers above.
    from app.agent.fitness_tools import FITNESS_TOOLS

    return [*ALL_TOOLS, *FITNESS_TOOLS]


class ToolRegistry:
    def __init__(self, tools: list[Tool]):
        self.tools = {t.name: t for t in tools}

    @classmethod
    def default(cls, *, allow_writes: bool) -> "ToolRegistry":
        return cls([t for t in builtin_tools() if allow_writes or t.permission == Permission.read])

    @classmethod
    async def load(
        cls, session: AsyncSession, settings: Settings, *, allow_writes: bool
    ) -> "ToolRegistry":
        """The built-in tools plus those of connected integrations (Gmail, and
        the MCP tools the user switched on)."""
        from app.integrations.tools import integration_tools

        extra = await integration_tools(session, settings)
        builtin = builtin_tools()
        tools = [*builtin, *(t for t in extra if t.name not in {b.name for b in builtin})]
        return cls([t for t in tools if allow_writes or t.permission == Permission.read])

    @property
    def specs(self) -> list[ToolSpec]:
        return [t.spec for t in self.tools.values()]

    async def execute(
        self, ctx: ToolContext, name: str, arguments: dict[str, Any]
    ) -> tuple[bool, ToolOutcome]:
        """Run one tool. Never raises for model mistakes: returns (ok, outcome)."""
        tool = self.tools.get(name)
        if tool is None:
            known = ", ".join(self.tools)
            return False, ToolOutcome(
                data={"error": f"Unknown tool '{name}'. Available tools: {known}"},
                summary=f"Tried unknown tool '{name}'",
            )
        try:
            args = tool.args.model_validate(arguments)
        except ValidationError as exc:
            return False, _failure(tool, _first_error(exc))
        try:
            if tool.permission == Permission.write and ctx.hold_writes:
                return True, await _hold(ctx, tool, args)
            async with ctx.session.begin_nested():
                outcome = await tool.run(ctx, args)
        except ToolError as exc:
            return False, _failure(tool, str(exc))
        except AppError as exc:  # service-layer validation: not found, invalid data...
            return False, _failure(tool, exc.message)
        except Exception:
            logger.exception("Tool %s failed", name)
            return False, _failure(tool, "internal error while running the tool")
        return True, outcome


class _DryRun(Exception):
    def __init__(self, outcome: ToolOutcome):
        self.outcome = outcome


# Past tense (what a tool reports) -> what is proposed.
PROPOSAL_VERBS = {
    "Created": "Create",
    "Updated": "Update",
    "Remembered:": "Remember:",
    "Forgot:": "Forget:",
    "Scheduled": "Schedule",
    "Logged": "Log",
}


def proposal(summary: str) -> str:
    first, _, rest = summary.partition(" ")
    return f"{PROPOSAL_VERBS.get(first, first)} {rest}".strip()


async def _hold(ctx: ToolContext, tool: Tool, args: ToolArgs) -> ToolOutcome:
    """Check a write by running it in a savepoint that is always rolled back,
    then store it as an approval. Mistakes surface now, so the model can fix
    them; the real change happens only when the user approves."""
    if tool.external:
        # Running it to check would already act on the outside world.
        shown = to_text(args.model_dump(exclude_unset=True))
        summary = f"Use {tool.origin or 'external'} tool '{tool.name}' with {shown[:300]}"
    else:
        try:
            async with ctx.session.begin_nested():
                raise _DryRun(await tool.run(ctx, args))
        except _DryRun as dry:
            checked = dry.outcome
        summary = proposal(checked.summary)
    approval = Approval(
        tool=tool.name,
        arguments=json.loads(args.model_dump_json(exclude_unset=True)),
        summary=summary,
        timezone=ctx.tz.key,
        automation_id=ctx.automation_id,
        conversation_id=ctx.conversation_id,
        run_id=ctx.run_id,
    )
    ctx.session.add(approval)
    await ctx.session.flush()
    notify(
        ctx.session,
        kind=NotificationKind.approval,
        title=f"Approve? {summary}",
        approval_id=approval.id,
        automation_id=ctx.automation_id,
        conversation_id=ctx.conversation_id,
    )
    return ToolOutcome(
        data={
            "status": "waiting_for_approval",
            "approval_id": str(approval.id),
            "proposed": summary,
            "note": "Nothing has changed yet. The user will approve or reject this.",
        },
        summary=f"Waiting for approval: {summary}",
        approval_id=approval.id,
    )


def _failure(tool: Tool, message: str) -> ToolOutcome:
    return ToolOutcome(data={"error": message}, summary=f"{tool.name} failed: {message}")


def to_text(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)
