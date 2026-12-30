"""Health and fitness figures for the assistant and Today: trends, last
workout and usual training days.

Everything is calculated here, from the data, so a model only ever has to
read a number and never has to work one out.
"""

import uuid
from collections import Counter
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BodyMeasurement, BodyMetric, Exercise, Workout, WorkoutSet
from app.models.enums import MetricDimension
from app.schemas.fitness import FitnessOverview, OverviewWeight, OverviewWorkout, Units

TREND_DAYS = 30
ROUTINE_WEEKS = 8
# A weekday is a usual training day when at least this many of the last
# ROUTINE_WEEKS weeks had a workout on it.
ROUTINE_MIN = 3
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

# unit -> (dimension, how much of the stored unit one of these is)
UNITS: dict[str, tuple[str, float]] = {
    "kg": ("mass", 1),
    "lb": ("mass", 0.45359237),
    "st": ("mass", 6.35029318),
    "cm": ("length", 1),
    "in": ("length", 2.54),
    "km": ("distance", 1000),
    "m": ("distance", 1),
    "mi": ("distance", 1609.344),
}
SHOWN: dict[str, dict[str, str]] = {
    "metric": {"mass": "kg", "length": "cm", "distance": "km"},
    "imperial": {"mass": "lb", "length": "in", "distance": "mi"},
}
DECIMALS = {"kg": 2, "lb": 1, "cm": 1, "in": 2, "km": 2, "mi": 2}


def tidy(value: float, decimals: int = 2) -> str:
    """At most `decimals` decimals and no trailing zeros."""
    text = f"{float(value):.{decimals}f}"
    text = text.rstrip("0").rstrip(".") if "." in text else text
    return "0" if text == "-0" else text


def show(dimension: str, stored: float, units: Units) -> str:
    """A stored mass, length or distance in the user's units: "71.4 kg"."""
    unit = SHOWN[units][dimension]
    return f"{tidy(float(stored) / UNITS[unit][1], DECIMALS[unit])} {unit}"


def show_metric(metric: BodyMetric, stored: float, units: Units) -> str:
    if metric.dimension in (MetricDimension.mass, MetricDimension.length):
        return show(metric.dimension.value, stored, units)
    if metric.dimension == MetricDimension.percent:
        return f"{tidy(stored)}%"
    return f"{tidy(stored)} {metric.unit}"


def show_duration(seconds: int) -> str:
    minutes, rest = divmod(seconds, 60)
    return " ".join(
        x for x in (f"{minutes} min" if minutes else "", f"{rest} s" if rest else "") if x
    )


def show_set(x: WorkoutSet, units: Units) -> str:
    weight = show("mass", x.weight_kg, units) if x.weight_kg else ""
    if x.reps is not None:
        return f"{x.reps} x {weight}" if weight else f"{x.reps} reps"
    time = show_duration(x.duration_seconds) if x.duration_seconds else ""
    if x.distance_m:
        distance = show("distance", x.distance_m, units)
        return f"{distance} in {time}" if time else distance
    return f"{time} with {weight}" if weight else time


async def overview(session: AsyncSession, today: date) -> FitnessOverview:
    return FitnessOverview(
        weight=await _weight(session, today),
        **await _training(session, today),
    )


async def _weight(session: AsyncSession, today: date) -> OverviewWeight | None:
    metric = await session.scalar(
        select(BodyMetric)
        .where(BodyMetric.dimension == MetricDimension.mass, ~BodyMetric.archived)
        .order_by(BodyMetric.position, BodyMetric.name)
        .limit(1)
    )
    if metric is None:
        return None
    rows = select(BodyMeasurement).where(
        BodyMeasurement.metric_id == metric.id, BodyMeasurement.measured_on <= today
    )
    newest = BodyMeasurement.measured_on.desc()
    latest = await session.scalar(rows.order_by(newest).limit(1))
    if latest is None:
        return None
    # Compared with about a month before the latest value, or with the oldest
    # value when there is less than a month of data.
    start = latest.measured_on - timedelta(days=TREND_DAYS)
    before = await session.scalar(
        rows.where(BodyMeasurement.measured_on <= start).order_by(newest).limit(1)
    ) or await session.scalar(rows.order_by(BodyMeasurement.measured_on).limit(1))
    compared = before if before is not None and before.id != latest.id else None
    return OverviewWeight(
        metric_id=metric.id,
        name=metric.name,
        value_kg=latest.value,
        measured_on=latest.measured_on,
        change_kg=latest.value - compared.value if compared else None,
        since=compared.measured_on if compared else None,
    )


async def _training(session: AsyncSession, today: date) -> dict[str, Any]:
    done = select(WorkoutSet.id).where(WorkoutSet.workout_id == Workout.id, WorkoutSet.done)
    workouts = select(Workout).where(Workout.performed_on <= today, done.exists())
    last = await session.scalar(
        workouts.order_by(Workout.performed_on.desc(), Workout.created_at.desc()).limit(1)
    )
    if last is None:
        return {"last_workout": None, "workouts_last_7_days": 0, "usual_days": []}
    since = today - timedelta(weeks=ROUTINE_WEEKS)
    days = set(
        await session.scalars(
            select(Workout.performed_on).where(
                Workout.performed_on > since, Workout.performed_on <= today, done.exists()
            )
        )
    )
    per_weekday = Counter(d.weekday() for d in days)
    names = await exercise_names(session, {x.exercise_id for x in last.sets if x.done})
    ordered = dict.fromkeys(names[x.exercise_id] for x in last.sets if x.done)
    return {
        "last_workout": OverviewWorkout(
            id=last.id, name=last.name, performed_on=last.performed_on, exercises=list(ordered)
        ),
        "workouts_last_7_days": sum(d > today - timedelta(days=7) for d in days),
        "usual_days": [WEEKDAYS[d] for d in range(7) if per_weekday[d] >= ROUTINE_MIN],
    }


async def exercise_names(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await session.execute(select(Exercise.id, Exercise.name).where(Exercise.id.in_(ids)))
    return {k: v for k, v in rows}


def as_lines(o: FitnessOverview, units: Units) -> list[str]:
    """The overview for the assistant's context. Empty when nothing is logged."""
    lines = []
    if o.weight:
        w = o.weight
        text = f"- {w.name}: {show('mass', w.value_kg, units)} on {w.measured_on}"
        if w.change_kg is not None:
            sign = "+" if w.change_kg > 0 else ""
            text += f" ({sign}{show('mass', w.change_kg, units)} since {w.since})"
        lines.append(text)
    if o.last_workout:
        x = o.last_workout
        lines.append(f"- Last workout: {x.name} on {x.performed_on} ({', '.join(x.exercises[:6])})")
        lines.append(f"- Workout days in the last 7 days: {o.workouts_last_7_days}")
    if o.usual_days:
        lines.append(f"- Usually trains on: {', '.join(o.usual_days)}")
    return lines
