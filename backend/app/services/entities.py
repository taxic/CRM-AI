"""Services for each core entity, built on EntityService."""

import uuid
from typing import Any

from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidDataError
from app.models import (
    Commitment,
    Event,
    EventAttendee,
    Interaction,
    InteractionParticipant,
    Memory,
    Person,
    Project,
    Task,
)
from app.models.enums import CommitmentStatus, EntityType, ProjectStatus, TaskStatus
from app.schemas import entities as s
from app.schemas import memory as ms
from app.services.base import EntityService


async def _check_people(session: AsyncSession, person_ids: list[uuid.UUID], field: str) -> None:
    if len(set(person_ids)) != len(person_ids):
        raise InvalidDataError(f"{field}: each person may appear only once")
    if not person_ids:
        return
    found = set(await session.scalars(select(Person.id).where(Person.id.in_(person_ids))))
    missing = [str(i) for i in person_ids if i not in found]
    if missing:
        raise InvalidDataError(f"{field}: no people record with id {', '.join(missing)}")


async def _replace_members(
    session: AsyncSession,
    collection: list,
    items: list[dict[str, Any]],
    *,
    field: str,
    attr: str,
    factory,
) -> dict[str, Any]:
    """Make a person collection (attendees, participants) match `items`.

    Existing rows are updated in place so a person keeps their row; returns
    the audit diff, or {} when nothing changed.
    """
    await _check_people(session, [i["person_id"] for i in items], field)
    before = sorted((str(m.person_id), getattr(m, attr).value) for m in collection)
    wanted = {i["person_id"]: i[attr] for i in items}
    for member in list(collection):
        if member.person_id not in wanted:
            collection.remove(member)
        else:
            setattr(member, attr, wanted.pop(member.person_id))
    for person_id, value in wanted.items():
        collection.append(factory(person_id=person_id, **{attr: value}))
    after = sorted((str(m.person_id), getattr(m, attr).value) for m in collection)
    return {} if before == after else {field: [before, after]}


class PersonService(EntityService[Person]):
    entity_type = EntityType.person
    model = Person
    label_field = "name"
    search_fields = ("name", "email", "organization", "job_title")

    def order_by(self):
        return (func.lower(Person.name),)

    def filter_clauses(self, f: s.PersonFilters):
        return [Person.status == f.status] if f.status else []


class ProjectService(EntityService[Project]):
    entity_type = EntityType.project
    model = Project
    label_field = "name"
    search_fields = ("name", "description")
    completion = ("status", frozenset({ProjectStatus.completed}), "completed_at")

    def order_by(self):
        return (func.lower(Project.name),)

    def filter_clauses(self, f: s.ProjectFilters):
        return [Project.status == f.status] if f.status else []

    def validate(self, obj: Project) -> None:
        if obj.start_date and obj.target_date and obj.target_date < obj.start_date:
            raise InvalidDataError("target_date must not be before start_date")


class TaskService(EntityService[Task]):
    entity_type = EntityType.task
    model = Task
    search_fields = ("title", "description")
    completion = ("status", frozenset({TaskStatus.done}), "completed_at")

    def order_by(self):
        return (Task.due_at.asc().nulls_last(), Task.created_at.desc())

    def filter_clauses(self, f: s.TaskFilters):
        clauses = []
        if f.status:
            clauses.append(Task.status.in_(f.status))
        if f.priority:
            clauses.append(Task.priority == f.priority)
        if f.project_id:
            clauses.append(Task.project_id == f.project_id)
        if f.due_before:
            clauses.append(Task.due_at < f.due_before)
        if f.due_after:
            clauses.append(Task.due_at >= f.due_after)
        return clauses


class EventService(EntityService[Event]):
    entity_type = EntityType.event
    model = Event
    search_fields = ("title", "description", "location")
    child_fields = frozenset({"attendees"})

    def order_by(self):
        return (Event.starts_at.asc(),)

    def filter_clauses(self, f: s.EventFilters):
        clauses = []
        if f.status:
            clauses.append(Event.status == f.status)
        if f.project_id:
            clauses.append(Event.project_id == f.project_id)
        if f.person_id:
            clauses.append(
                exists().where(
                    EventAttendee.event_id == Event.id, EventAttendee.person_id == f.person_id
                )
            )
        if f.window_start:
            clauses.append(
                or_(
                    func.coalesce(Event.ends_at, Event.starts_at) >= f.window_start,
                    Event.recurrence_rule.is_not(None),
                )
            )
        if f.window_end:
            clauses.append(Event.starts_at < f.window_end)
        return clauses

    def validate(self, obj: Event) -> None:
        if obj.ends_at is not None and obj.ends_at < obj.starts_at:
            raise InvalidDataError("ends_at must not be before starts_at")

    async def apply_children(self, session, obj: Event, data):
        if "attendees" not in data:
            return {}
        return await _replace_members(
            session,
            obj.attendees,
            data["attendees"],
            field="attendees",
            attr="response",
            factory=EventAttendee,
        )

    def children_snapshot(self, obj: Event):
        return {"attendees": [[str(a.person_id), a.response.value] for a in obj.attendees]}


class CommitmentService(EntityService[Commitment]):
    entity_type = EntityType.commitment
    model = Commitment
    search_fields = ("title", "description")
    completion = ("status", frozenset({CommitmentStatus.fulfilled}), "fulfilled_at")

    def order_by(self):
        return (Commitment.due_at.asc().nulls_last(), Commitment.created_at.desc())

    def filter_clauses(self, f: s.CommitmentFilters):
        clauses = []
        if f.status:
            clauses.append(Commitment.status == f.status)
        if f.direction:
            clauses.append(Commitment.direction == f.direction)
        if f.person_id:
            clauses.append(Commitment.person_id == f.person_id)
        if f.project_id:
            clauses.append(Commitment.project_id == f.project_id)
        if f.due_before:
            clauses.append(Commitment.due_at < f.due_before)
        return clauses


class InteractionService(EntityService[Interaction]):
    entity_type = EntityType.interaction
    model = Interaction
    search_fields = ("title", "summary")
    child_fields = frozenset({"participants"})

    def label(self, obj: Interaction) -> str:
        return obj.title or f"{obj.kind.value} at {obj.occurred_at.isoformat()}"

    def order_by(self):
        return (Interaction.occurred_at.desc(),)

    def filter_clauses(self, f: s.InteractionFilters):
        clauses = []
        if f.kind:
            clauses.append(Interaction.kind == f.kind)
        if f.person_id:
            clauses.append(
                exists().where(
                    InteractionParticipant.interaction_id == Interaction.id,
                    InteractionParticipant.person_id == f.person_id,
                )
            )
        if f.occurred_after:
            clauses.append(Interaction.occurred_at >= f.occurred_after)
        if f.occurred_before:
            clauses.append(Interaction.occurred_at < f.occurred_before)
        return clauses

    async def apply_children(self, session, obj: Interaction, data):
        if "participants" not in data:
            return {}
        return await _replace_members(
            session,
            obj.participants,
            data["participants"],
            field="participants",
            attr="role",
            factory=InteractionParticipant,
        )

    def children_snapshot(self, obj: Interaction):
        return {"participants": [[str(p.person_id), p.role.value] for p in obj.participants]}


class MemoryService(EntityService[Memory]):
    entity_type = EntityType.memory
    model = Memory
    search_fields = ("content",)

    def label(self, obj: Memory) -> str:
        text = " ".join(obj.content.split())
        return text if len(text) <= 60 else text[:57] + "..."

    def order_by(self):
        return (Memory.updated_at.desc(),)

    def filter_clauses(self, f: ms.MemoryFilters):
        clauses = []
        if f.kind:
            clauses.append(Memory.kind == f.kind)
        if f.status:
            clauses.append(Memory.status == f.status)
        if f.person_id:
            clauses.append(Memory.person_id == f.person_id)
        if f.project_id:
            clauses.append(Memory.project_id == f.project_id)
        return clauses


people = PersonService()
projects = ProjectService()
tasks = TaskService()
events = EventService()
commitments = CommitmentService()
interactions = InteractionService()
memories = MemoryService()

SERVICES: dict[EntityType, EntityService] = {
    svc.entity_type: svc
    for svc in (
        people,
        projects,
        tasks,
        events,
        commitments,
        interactions,
        memories,
    )
}
