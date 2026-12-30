"""API schemas for health and fitness. Values are in kg, cm, metres and seconds."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, ClassVar, Literal

from pydantic import AfterValidator, BaseModel, Field, model_validator

from app.models.enums import Actor, ExerciseKind, MetricDimension, MuscleGroup
from app.schemas.common import (
    InputModel,
    Limit,
    LongText,
    Offset,
    ReadModel,
    UpdateModel,
    text_field,
)


def _not_future(value: date) -> date:
    # One day of slack: the user's "today" can be ahead of UTC.
    if value > datetime.now(UTC).date() + timedelta(days=1):
        raise ValueError("the date is in the future")
    if value.year < 1900:
        raise ValueError("the date is too far in the past")
    return value


PastDay = Annotated[date, AfterValidator(_not_future)]
ShortName = text_field(100)
Units = Literal["metric", "imperial"]

Value = Annotated[float, Field(ge=0, le=100_000, allow_inf_nan=False)]
Reps = Annotated[int, Field(ge=1, le=10_000)]
WeightKg = Annotated[float, Field(ge=0, le=2_000, allow_inf_nan=False)]
Seconds = Annotated[int, Field(ge=1, le=7 * 86_400)]
Metres = Annotated[float, Field(gt=0, le=2_000_000, allow_inf_nan=False)]


class FitnessSettings(InputModel):
    units: Units = "metric"


# --- body measurements ------------------------------------------------------


class MetricCreate(InputModel):
    name: ShortName
    dimension: MetricDimension
    unit: text_field(20) | None = None

    @model_validator(mode="after")
    def _unit(self):
        if self.dimension == MetricDimension.other and not self.unit:
            raise ValueError("give the unit, for example bpm")
        if self.dimension != MetricDimension.other and self.unit:
            raise ValueError("unit is only for metrics of dimension 'other'")
        return self


class MetricUpdate(UpdateModel):
    required_fields: ClassVar[frozenset[str]] = frozenset({"name", "archived"})

    name: ShortName | None = None
    archived: bool | None = None


class MeasurementRead(ReadModel):
    id: uuid.UUID
    metric_id: uuid.UUID
    measured_on: date
    value: float
    origin: Actor


class MetricRead(ReadModel):
    id: uuid.UUID
    name: str
    dimension: MetricDimension
    unit: str | None
    archived: bool


class MetricSummary(MetricRead):
    latest: MeasurementRead | None = None
    previous: MeasurementRead | None = None


class MeasurementItem(InputModel):
    metric_id: uuid.UUID
    value: Value


class MeasurementsCreate(InputModel):
    """Several measurements taken on one day."""

    measured_on: PastDay
    items: Annotated[list[MeasurementItem], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def _once_each(self):
        if len({i.metric_id for i in self.items}) != len(self.items):
            raise ValueError("each metric can only be given once")
        return self


# --- exercises and workouts ---------------------------------------------------


class ExerciseCreate(InputModel):
    name: ShortName
    kind: ExerciseKind = ExerciseKind.strength
    muscle_group: MuscleGroup | None = None


class ExerciseUpdate(UpdateModel):
    # The kind is fixed: it decides what the existing sets mean.
    required_fields: ClassVar[frozenset[str]] = frozenset({"name", "archived"})

    name: ShortName | None = None
    muscle_group: MuscleGroup | None = None
    archived: bool | None = None


class ExerciseRead(ReadModel):
    id: uuid.UUID
    name: str
    kind: ExerciseKind
    muscle_group: MuscleGroup | None
    archived: bool


class ExerciseSummary(ExerciseRead):
    last_done_on: date | None = None
    workouts: int = 0


class SetValues(InputModel):
    reps: Reps | None = None
    weight_kg: WeightKg | None = None
    duration_seconds: Seconds | None = None
    distance_m: Metres | None = None


class SetCreate(SetValues):
    exercise_id: uuid.UUID
    done: bool = True


class SetUpdate(SetValues):
    """Only the fields that are sent change; null clears one."""

    done: bool = True


class SetRead(ReadModel):
    id: uuid.UUID
    exercise_id: uuid.UUID
    position: int
    reps: int | None
    weight_kg: float | None
    duration_seconds: int | None
    distance_m: float | None
    done: bool


class WorkoutCreate(InputModel):
    performed_on: PastDay
    name: text_field(200) | None = None
    notes: LongText | None = None
    # Repeat an earlier workout: its sets are copied as not done yet.
    copy_from: uuid.UUID | None = None


class WorkoutUpdate(UpdateModel):
    required_fields: ClassVar[frozenset[str]] = frozenset({"performed_on", "name"})

    performed_on: PastDay | None = None
    name: text_field(200) | None = None
    notes: LongText | None = None


class WorkoutRead(ReadModel):
    id: uuid.UUID
    performed_on: date
    name: str
    notes: str | None
    origin: Actor
    sets: list[SetRead]


class ExerciseSession(BaseModel):
    """What was done of one exercise in one workout."""

    workout_id: uuid.UUID
    performed_on: date
    sets: list[SetRead]


class WorkoutDetail(WorkoutRead):
    exercises: list[ExerciseRead]
    # Per exercise id: the last time it was done before this workout.
    last_time: dict[uuid.UUID, ExerciseSession]


class WorkoutFilters(InputModel):
    limit: Limit = 20
    offset: Offset = 0


class ProgressPoint(BaseModel):
    performed_on: date
    value: float


class ExerciseHistory(BaseModel):
    exercise: ExerciseRead
    # What `best` and `progress` compare.
    measure: Literal["weight_kg", "reps", "duration_seconds", "distance_m"]
    best: SetRead | None
    best_on: date | None
    progress: list[ProgressPoint]
    sessions: list[ExerciseSession]  # newest first


# --- overview (Today and the assistant) -----------------------------------------


class OverviewWeight(BaseModel):
    metric_id: uuid.UUID
    name: str
    value_kg: float
    measured_on: date
    # Since about a month earlier; null with a single measurement.
    change_kg: float | None
    since: date | None


class OverviewWorkout(BaseModel):
    id: uuid.UUID
    name: str
    performed_on: date
    exercises: list[str]


class FitnessOverview(BaseModel):
    weight: OverviewWeight | None
    last_workout: OverviewWorkout | None
    workouts_last_7_days: int
    usual_days: list[str]
