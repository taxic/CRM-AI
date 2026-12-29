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


class ReminderSource(StrEnum):
    """`auto`: planned from a task's due time or an event's start.
    `custom`: added by the user or the assistant."""

    auto = "auto"
    custom = "custom"


class ReminderStatus(StrEnum):
    scheduled = "scheduled"
    sent = "sent"
    cancelled = "cancelled"


class NotificationKind(StrEnum):
    reminder = "reminder"
    automation = "automation"
    approval = "approval"
    system = "system"
    # Phase 8: the daily briefing, and an assistant run that continued after approvals.
    briefing = "briefing"
    assistant = "assistant"


class NotificationStatus(StrEnum):
    unread = "unread"
    read = "read"
    dismissed = "dismissed"


class ScheduleKind(StrEnum):
    """`daily`: at a time of day on chosen weekdays. `interval`: every N minutes."""

    daily = "daily"
    interval = "interval"


class AutomationAction(StrEnum):
    """`notify`: post a fixed message. `assistant`: run a prompt, post the answer.
    `briefing`: build the daily briefing and post it (Phase 8)."""

    notify = "notify"
    assistant = "assistant"
    briefing = "briefing"


class JobStatus(StrEnum):
    succeeded = "succeeded"
    failed = "failed"
    # Failed, and another attempt is scheduled.
    retrying = "retrying"


class ApprovalStatus(StrEnum):
    pending = "pending"
    # Approved and carried out.
    approved = "approved"
    rejected = "rejected"
    # Approved, but carrying it out failed (e.g. the task was deleted meanwhile).
    failed = "failed"


class IntegrationKind(StrEnum):
    """`google`: Google Calendar and Gmail (read-only). `mcp`: an MCP server whose
    tools the assistant may use."""

    google = "google"
    mcp = "mcp"


class IntegrationStatus(StrEnum):
    """`pending`: waiting for the user to sign in. `connected`: working.
    `needs_auth`: the sign-in expired or was revoked. `error`: the last
    connection or sync failed (see last_error)."""

    pending = "pending"
    connected = "connected"
    needs_auth = "needs_auth"
    error = "error"


class AgentRunStatus(StrEnum):
    """One assistant run (a LangGraph thread). `waiting`: paused until the
    approvals it proposed are decided, then resumed by the worker."""

    running = "running"
    waiting = "waiting"
    done = "done"
    failed = "failed"


class SuggestionKind(StrEnum):
    """Follow-ups the app proposes (Phase 8):

    awaiting_reply     you emailed someone and they have not answered
    reply_needed       someone emailed you and you have not answered
    meeting_follow_up  a meeting with people just ended
    reconnect          you are overdue to be in touch with someone
    new_person         someone you email is not in the app yet
    commitment         a promise spotted in an email
    """

    awaiting_reply = "awaiting_reply"
    reply_needed = "reply_needed"
    meeting_follow_up = "meeting_follow_up"
    reconnect = "reconnect"
    new_person = "new_person"
    commitment = "commitment"


class SuggestionStatus(StrEnum):
    pending = "pending"
    accepted = "accepted"
    dismissed = "dismissed"
    # No longer relevant (the reply arrived, the person was added by hand...).
    expired = "expired"


class MetricDimension(StrEnum):
    mass = "mass"
    length = "length"
    percent = "percent"
    other = "other"


class ExerciseKind(StrEnum):
    """Which numbers a set records: strength is reps (and weight), cardio is
    time and distance, timed is time only (a plank)."""

    strength = "strength"
    cardio = "cardio"
    timed = "timed"


class MuscleGroup(StrEnum):
    legs = "legs"
    glutes = "glutes"
    back = "back"
    chest = "chest"
    shoulders = "shoulders"
    arms = "arms"
    core = "core"
    full_body = "full_body"
