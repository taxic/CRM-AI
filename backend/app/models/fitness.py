"""Health and fitness: body measurements and workouts.

(Named "fitness" because "health" in this codebase is the system status check.)

* `BodyMetric` is something the user measures (weight, waist, left biceps...),
  and `BodyMeasurement` its value on one day.
* `Exercise` is an entry in the exercise list; a `Workout` is one training
  session, made of `WorkoutSet` rows.

Values are always stored in metric units (kg, cm, metres, seconds). Showing
lb, inches or miles is a display setting, so switching never alters data.
"""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.common import IdMixin, ProvenanceMixin, TimestampMixin, enum_column
from app.models.enums import ExerciseKind, MetricDimension, MuscleGroup


class BodyMetric(IdMixin, TimestampMixin, Base):
    __tablename__ = "body_metrics"
    __table_args__ = (
        Index("uq_body_metrics_name_lower", text("lower(name)"), unique=True),
        CheckConstraint("(dimension = 'other') = (unit IS NOT NULL)", name="unit_only_for_other"),
    )

    name: Mapped[str] = mapped_column(String(100))
    # What kind of quantity it is, which decides the unit: mass is kg, length
    # is cm, percent is %. `other` has its own unit text ("bpm").
    dimension: Mapped[MetricDimension] = mapped_column(enum_column(MetricDimension, "dimension"))
    unit: Mapped[str | None] = mapped_column(String(20))
    position: Mapped[int] = mapped_column(Integer, default=1000, server_default="1000")
    # Hidden metrics keep their history but leave the forms and overview.
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class BodyMeasurement(IdMixin, TimestampMixin, ProvenanceMixin, Base):
    __tablename__ = "body_measurements"
    __table_args__ = (
        # One value per metric per day: measuring again corrects the day's value.
        UniqueConstraint("metric_id", "measured_on"),
        CheckConstraint("value >= 0", name="value_not_negative"),
    )

    metric_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("body_metrics.id", ondelete="CASCADE")
    )
    measured_on: Mapped[date] = mapped_column(Date)
    value: Mapped[Decimal] = mapped_column(Numeric(10, 3))


class Exercise(IdMixin, TimestampMixin, Base):
    __tablename__ = "exercises"
    __table_args__ = (Index("uq_exercises_name_lower", text("lower(name)"), unique=True),)

    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[ExerciseKind] = mapped_column(enum_column(ExerciseKind, "kind"))
    muscle_group: Mapped[MuscleGroup | None] = mapped_column(
        enum_column(MuscleGroup, "muscle_group")
    )
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class Workout(IdMixin, TimestampMixin, ProvenanceMixin, Base):
    __tablename__ = "workouts"

    performed_on: Mapped[date] = mapped_column(Date, index=True)
    name: Mapped[str] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)

    sets: Mapped[list["WorkoutSet"]] = relationship(
        order_by="WorkoutSet.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )


class WorkoutSet(IdMixin, TimestampMixin, Base):
    __tablename__ = "workout_sets"
    __table_args__ = (
        CheckConstraint(
            "reps IS NOT NULL OR duration_seconds IS NOT NULL OR distance_m IS NOT NULL",
            name="measures_something",
        ),
        Index(None, "workout_id", "position"),
    )

    workout_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("workouts.id", ondelete="CASCADE")
    )
    exercise_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("exercises.id", ondelete="RESTRICT"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    reps: Mapped[int | None] = mapped_column(Integer)
    # Empty for bodyweight exercises.
    weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(8, 3))
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    distance_m: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    # False for sets copied from an earlier workout and not performed yet.
    # Only done sets count in histories, bests and totals.
    done: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
