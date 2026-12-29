"""ORM models. Importing this package registers every table on `Base.metadata`."""

from app.models.assistant import Conversation, ConversationMessage
from app.models.automation import (
    Approval,
    Automation,
    JobRun,
    Notification,
    Reminder,
    WorkerHeartbeat,
)
from app.models.entities import (
    Commitment,
    Event,
    EventAttendee,
    Interaction,
    InteractionParticipant,
    Person,
    Project,
    Task,
)
from app.models.enums import EntityType
from app.models.fitness import BodyMeasurement, BodyMetric, Exercise, Workout, WorkoutSet
from app.models.integrations import Integration
from app.models.intelligence import (
    AgentCheckpoint,
    AgentCheckpointWrite,
    AgentRun,
    AppState,
    Briefing,
    Suggestion,
)
from app.models.memory import Embedding, Memory
from app.models.provenance import Activity, EntityLink, Source

ENTITY_MODELS: dict[EntityType, type] = {
    EntityType.person: Person,
    EntityType.project: Project,
    EntityType.task: Task,
    EntityType.event: Event,
    EntityType.commitment: Commitment,
    EntityType.interaction: Interaction,
    EntityType.memory: Memory,
}

__all__ = [
    "ENTITY_MODELS",
    "Activity",
    "AgentCheckpoint",
    "AgentCheckpointWrite",
    "AgentRun",
    "AppState",
    "Briefing",
    "Approval",
    "Automation",
    "BodyMeasurement",
    "BodyMetric",
    "Commitment",
    "Conversation",
    "ConversationMessage",
    "Embedding",
    "EntityLink",
    "Event",
    "EventAttendee",
    "Exercise",
    "Integration",
    "Interaction",
    "JobRun",
    "InteractionParticipant",
    "Memory",
    "Notification",
    "Person",
    "Project",
    "Reminder",
    "Source",
    "Suggestion",
    "Task",
    "WorkerHeartbeat",
    "Workout",
    "WorkoutSet",
]
