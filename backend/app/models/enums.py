"""Enumerations used by the core data model.

Stored as plain strings with a CHECK constraint (not native Postgres enums), so
adding a value is a small, reversible migration.
"""

from enum import StrEnum


class EntityType(StrEnum):
    """Core entities that can be linked to each other and audited."""

    person = "person"
    project = "project"
    task = "task"
    event = "event"
    commitment = "commitment"
    interaction = "interaction"
    memory = "memory"


class Actor(StrEnum):
    """Who created a record or performed an action.

    `user` is the person using the system, `assistant` is the AI acting through
    validated operations, `integration` is a connector importing data, and
    `system` is the application itself (migrations, scheduled jobs).
    """

    user = "user"
    assistant = "assistant"
    integration = "integration"
    system = "system"


class SourceKind(StrEnum):
    """Where a piece of information came from."""

    email = "email"
    calendar = "calendar"
    message = "message"
    document = "document"
    web = "web"
    note = "note"
    import_ = "import"
    other = "other"


class PersonStatus(StrEnum):
    active = "active"
    archived = "archived"


class ProjectStatus(StrEnum):
    active = "active"
    on_hold = "on_hold"
    completed = "completed"
    cancelled = "cancelled"
    archived = "archived"


class TaskStatus(StrEnum):
    todo = "todo"
    in_progress = "in_progress"
    waiting = "waiting"
    done = "done"
    cancelled = "cancelled"


class Priority(StrEnum):
    low = "low"
    normal = "normal"
    high = "high"
    urgent = "urgent"


class EventStatus(StrEnum):
    tentative = "tentative"
    confirmed = "confirmed"
    cancelled = "cancelled"


class AttendeeResponse(StrEnum):
    needs_action = "needs_action"
    accepted = "accepted"
    tentative = "tentative"
    declined = "declined"


class CommitmentDirection(StrEnum):
    """`outgoing`: the user promised something. `incoming`: someone promised the user."""

    outgoing = "outgoing"
    incoming = "incoming"


class CommitmentStatus(StrEnum):
    open = "open"
    fulfilled = "fulfilled"
    cancelled = "cancelled"


class InteractionKind(StrEnum):
    email = "email"
    meeting = "meeting"
    call = "call"
    message = "message"
    note = "note"
    other = "other"


class InteractionDirection(StrEnum):
    inbound = "inbound"
    outbound = "outbound"


class ParticipantRole(StrEnum):
    participant = "participant"
    sender = "sender"
    recipient = "recipient"
    mentioned = "mentioned"


class ActivityAction(StrEnum):
    created = "created"
    updated = "updated"
    deleted = "deleted"


class MemoryKind(StrEnum):
    """What a memory is.

    `fact`: something true about the user's world ("Ana's daughter is Lucia").
    `preference`: how the user likes things ("prefers meetings before noon").
    `instruction`: how the assistant should behave ("always draft emails in Spanish").
    """

    fact = "fact"
    preference = "preference"
    instruction = "instruction"


class MemoryStatus(StrEnum):
    active = "active"
    archived = "archived"


class MessageRole(StrEnum):
    """A message in an assistant conversation."""

    user = "user"
    assistant = "assistant"
    tool = "tool"
