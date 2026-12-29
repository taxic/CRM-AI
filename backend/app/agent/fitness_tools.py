"""The assistant's health and fitness tools (see app/agent/tools.py).

Arguments are flat and one call logs one thing, which small models get right
far more often than nested lists of sets.
"""

import difflib
from datetime import date, timedelta
from typing import Any

from pydantic import Field, ValidationError, field_validator
from sqlalchemy import select

from app.agent.tools import (
    ACTOR,
    MAX_RESULTS,
    Permission,
    Tool,
    ToolArgs,
    ToolContext,
    ToolError,
    ToolOutcome,
    _first_error,
)
from app.models import BodyMetric, Exercise, Workout, WorkoutSet
from app.models.enums import ExerciseKind, MetricDimension, MuscleGroup
from app.schemas import fitness as s
from app.services import fitness as svc
from app.services.fitness_insights import SHOWN, UNITS, exercise_names, show_metric, show_set

MAX_VALUES = 40
UNIT_WORDS = {
    "kgs": "kg", "kilo": "kg", "kilos": "kg", "kilogram": "kg", "kilograms": "kg",
    "lbs": "lb", "pound": "lb", "pounds": "lb", "stone": "st", "stones": "st",
    "cms": "cm", "centimeters": "cm", "centimetres": "cm",
    "inch": "in", "inches": "in", '"': "in",
    "kms": "km", "kilometers": "km", "kilometres": "km",
    "meters": "m", "metres": "m", "mile": "mi", "miles": "mi",
}  # fmt: skip


def _day(value: str | None, ctx: ToolContext) -> date | None:
    if not value:
        return None
    text = value.strip().lower()
    today = ctx.now.astimezone(ctx.tz).date()
    if text in ("today", "yesterday"):
        return today - timedelta(days=text == "yesterday")
    try:
        return date.fromisoformat(text[:10])
    except ValueError as exc:
        raise ToolError(f"'{value}' is not a date; use YYYY-MM-DD") from exc


def _past_day(value: str | None, ctx: ToolContext) -> date:
    today = ctx.now.astimezone(ctx.tz).date()
    day = _day(value, ctx) or today
    if day > today:
        raise ToolError(f"{day} is in the future; only log what has already happened")
    return day


def _to_stored(value: float, unit: str | None, dimension: str, units: str) -> tuple[float, str]:
    """The value in the stored unit, and the unit used. No unit = the user's setting."""
    unit = unit.strip().lower().rstrip(".") if unit and unit.strip() else SHOWN[units][dimension]
    unit = UNIT_WORDS.get(unit, unit)
    found = UNITS.get(unit)
    if found is None or found[0] != dimension:
        allowed = ", ".join(u for u, (d, _) in UNITS.items() if d == dimension)
        raise ToolError(f"unit '{unit}' does not fit; use one of: {allowed}")
    return round(value * found[1], 3), unit


def _match(items: list[Any], name: str, noun: str) -> Any:
    """The item with this name; close names are suggested to the model."""
    wanted = " ".join(name.lower().replace("-", " ").split())
    names = {" ".join(i.name.lower().replace("-", " ").split()): i for i in items}
    if wanted in names:
        return names[wanted]
    if wanted.endswith("s") and wanted[:-1] in names:
        return names[wanted[:-1]]
    partial = [i for n, i in names.items() if wanted in n]
    if len(partial) == 1:
        return partial[0]
    close = [i.name for i in partial] or [
        names[n].name for n in difflib.get_close_matches(wanted, names, n=5, cutoff=0.5)
    ]
    hint = f"Did you mean: {', '.join(close[:8])}?" if close else ""
    raise ToolError(f"No {noun} called '{name}'. {hint}".strip())


async def _metric(ctx: ToolContext, name: str) -> BodyMetric:
    rows = await ctx.session.scalars(select(BodyMetric).where(~BodyMetric.archived))
    return _match(list(rows), name, "metric")


async def _exercise(ctx: ToolContext, name: str) -> Exercise:
    return _match(list(await ctx.session.scalars(select(Exercise))), name, "exercise")


# --- writes -------------------------------------------------------------------


class LogMeasurementArgs(ToolArgs):
    metric: str = Field(description="What was measured, e.g. Weight, Waist, Left biceps")
    value: float
    unit: str | None = Field(
        default=None, description="kg, lb, cm, in... Leave out if the user did not say"
    )
    date: str | None = Field(default=None, description="YYYY-MM-DD; default today")


async def log_measurement(ctx: ToolContext, a: LogMeasurementArgs) -> ToolOutcome:
    metric = await _metric(ctx, a.metric)
    units = (await svc.get_settings(ctx.session)).units
    day = _past_day(a.date, ctx)
    value = a.value
    if metric.dimension in (MetricDimension.mass, MetricDimension.length):
        value, a.unit = _to_stored(value, a.unit, metric.dimension.value, units)
    elif metric.dimension == MetricDimension.percent and value > 100:
        raise ToolError(f"{metric.name} is a percentage, so it cannot be over 100")
    # Held calls are stored with these arguments and run on approval, perhaps
    # days later: the day and unit must not be worked out again then.
    a.date = day.isoformat()
    try:
        item = s.MeasurementItem(metric_id=metric.id, value=value)
        data = s.MeasurementsCreate(measured_on=day, items=[item])
    except ValidationError as exc:
        raise ToolError(_first_error(exc)) from exc
    await svc.save_measurements(ctx.session, data, ACTOR)
    shown = show_metric(metric, value, units)
    return ToolOutcome(
        data={"logged": {"metric": metric.name, "value": shown, "date": a.date}},
        summary=f"Logged {metric.name} {shown} for {day}",
    )


class LogExerciseArgs(ToolArgs):
    exercise: str = Field(description="Name of the exercise, e.g. Bench press, Running")
    sets: int = Field(default=1, ge=1, le=30, description="How many identical sets")
    reps: int | None = Field(default=None, description="Repetitions per set")
    weight: float | None = Field(default=None, description="Leave out for bodyweight")
    weight_unit: str | None = Field(default=None, description="kg or lb, if the user said")
    minutes: float | None = Field(default=None, description="Time, for cardio or a plank")
    distance: float | None = Field(default=None, description="For cardio")
    distance_unit: str | None = Field(default=None, description="km, m or mi, if the user said")
    date: str | None = Field(default=None, description="YYYY-MM-DD; default today")
    new_exercise: bool = Field(
        default=False, description="true only to add an exercise that is not in the list yet"
    )

    @field_validator("reps", "sets", mode="before")
    @classmethod
    def _whole(cls, v: Any) -> Any:
        return int(v) if isinstance(v, float) and v.is_integer() else v


async def log_exercise(ctx: ToolContext, a: LogExerciseArgs) -> ToolOutcome:
    units = (await svc.get_settings(ctx.session)).units
    day = _past_day(a.date, ctx)
    values: dict[str, Any] = {"reps": a.reps}
    if a.weight:
        values["weight_kg"], a.weight_unit = _to_stored(a.weight, a.weight_unit, "mass", units)
    if a.distance:
        values["distance_m"], a.distance_unit = _to_stored(
            a.distance, a.distance_unit, "distance", units
        )
    if a.minutes:
        values["duration_seconds"] = round(a.minutes * 60)
    a.date = day.isoformat()  # fixed for a later approval, like the units
    try:
        checked = s.SetValues(**values)
    except ValidationError as exc:
        raise ToolError(_first_error(exc)) from exc
    values = checked.model_dump(exclude_none=True)

    try:
        exercise = await _exercise(ctx, a.exercise)
    except ToolError as exc:
        if not a.new_exercise:
            raise ToolError(
                f"{exc} If it really is another exercise, call again with new_exercise true."
            ) from exc
        kind = (
            ExerciseKind.strength
            if a.reps
            else ExerciseKind.cardio
            if a.distance
            else ExerciseKind.timed
        )
        try:
            created = s.ExerciseCreate(name=a.exercise, kind=kind)
        except ValidationError as invalid:
            raise ToolError(_first_error(invalid)) from invalid
        exercise = await svc.create_exercise(ctx.session, created, ACTOR)

    # Added to the day's latest workout, so one chat builds up one session.
    workout = await ctx.session.scalar(
        select(Workout)
        .where(Workout.performed_on == day)
        .order_by(Workout.created_at.desc())
        .limit(1)
    )
    if workout is None:
        workout = await svc.create_workout(ctx.session, s.WorkoutCreate(performed_on=day), ACTOR)
    # Sets planned by repeating a workout are filled in before adding new ones.
    planned = [x for x in workout.sets if x.exercise_id == exercise.id and not x.done]
    row = None
    for i in range(a.sets):
        if i < len(planned):
            row = await svc.update_set(
                ctx.session, planned[i].id, s.SetUpdate(**values, done=True), ACTOR
            )
        else:
            data = s.SetCreate(exercise_id=exercise.id, **values)
            row = await svc.add_set(ctx.session, workout.id, data, ACTOR)
    shown = show_set(row, units)
    count = f"{a.sets} sets of " if a.sets > 1 else ""
    return ToolOutcome(
        data={
            "logged": {
                "exercise": exercise.name,
                "sets": a.sets,
                "each": shown,
                "date": a.date,
                "workout": workout.name,
            }
        },
        summary=f"Logged {exercise.name}: {count}{shown} for {day}",
    )


# --- reads --------------------------------------------------------------------


class GetMeasurementsArgs(ToolArgs):
    metric: str | None = Field(
        default=None, description="e.g. Weight or Waist; leave out for the latest of everything"
    )
    start_date: str | None = Field(default=None, description="First day, YYYY-MM-DD")
    end_date: str | None = Field(default=None, description="Last day, YYYY-MM-DD")


async def get_measurements(ctx: ToolContext, a: GetMeasurementsArgs) -> ToolOutcome:
    units = (await svc.get_settings(ctx.session)).units
    if not a.metric:
        rows = [m for m in await svc.list_metrics(ctx.session) if m.latest and not m.archived]
        return ToolOutcome(
            data={
                "latest": [
                    {
                        "metric": m.name,
                        "value": show_metric(m, m.latest.value, units),
                        "date": m.latest.measured_on,
                    }
                    for m in rows
                ]
            },
            summary="Looked up the latest measurements",
        )
    metric = await _metric(ctx, a.metric)
    start, end = _day(a.start_date, ctx), _day(a.end_date, ctx)
    rows = await svc.list_measurements(ctx.session, metric.id, start)
    if end:
        rows = [r for r in rows if r.measured_on <= end]
    data: dict[str, Any] = {"metric": metric.name, "count": len(rows)}
    if rows:
        first, last = rows[0], rows[-1]
        low, high = (f(rows, key=lambda r: r.value) for f in (min, max))
        change = last.value - first.value

        def view(r) -> dict[str, Any]:
            return {"value": show_metric(metric, r.value, units), "date": r.measured_on}

        data |= {
            "first": view(first),
            "latest": view(last),
            "change": ("+" if change > 0 else "") + show_metric(metric, change, units),
            "lowest": view(low),
            "highest": view(high),
            "average": show_metric(metric, sum(r.value for r in rows) / len(rows), units),
            "recent_values": [view(r) for r in rows[-MAX_VALUES:]],
        }
    return ToolOutcome(data=data, summary=f"Looked up {metric.name}")


class GetWorkoutsArgs(ToolArgs):
    exercise: str | None = Field(default=None, description="Only this exercise; adds its best set")
    muscle_group: MuscleGroup | None = Field(default=None, description="Only this muscle group")
    start_date: str | None = Field(default=None, description="First day, YYYY-MM-DD")
    end_date: str | None = Field(default=None, description="Last day, YYYY-MM-DD")
    limit: int = Field(default=10, ge=1, le=MAX_RESULTS)

    @field_validator("muscle_group", mode="before")
    @classmethod
    def _group(cls, v: Any) -> Any:
        if not isinstance(v, str):
            return v
        v = v.strip().lower().replace(" ", "_")
        singular = {"leg": "legs", "arm": "arms", "shoulder": "shoulders", "abs": "core"}
        return singular.get(v, v) or None


async def get_workouts(ctx: ToolContext, a: GetWorkoutsArgs) -> ToolOutcome:
    units = (await svc.get_settings(ctx.session)).units
    exercise = await _exercise(ctx, a.exercise) if a.exercise else None
    start, end = _day(a.start_date, ctx), _day(a.end_date, ctx)

    # The done sets that match; workouts without any are left out.
    wanted = [WorkoutSet.done]
    if exercise:
        wanted.append(WorkoutSet.exercise_id == exercise.id)
    if a.muscle_group:
        group = select(Exercise.id).where(Exercise.muscle_group == a.muscle_group)
        wanted.append(WorkoutSet.exercise_id.in_(group))
    ids = select(WorkoutSet.workout_id).where(*wanted)
    clauses = [Workout.id.in_(ids)]
    if start:
        clauses.append(Workout.performed_on >= start)
    if end:
        clauses.append(Workout.performed_on <= end)
    found = list(
        await ctx.session.scalars(
            select(Workout)
            .where(*clauses)
            .order_by(Workout.performed_on.desc(), Workout.created_at.desc())
        )
    )
    shown = found[: a.limit]
    matching = set(
        await ctx.session.scalars(
            select(WorkoutSet.id).where(*wanted, WorkoutSet.workout_id.in_([w.id for w in shown]))
        )
    )
    names = await exercise_names(ctx.session, {x.exercise_id for w in shown for x in w.sets})
    today = ctx.now.astimezone(ctx.tz).date()

    def view(w: Workout) -> dict[str, Any]:
        done: dict[str, list[str]] = {}
        for x in w.sets:
            if x.id in matching:
                done.setdefault(names[x.exercise_id], []).append(show_set(x, units))
        return {
            "date": f"{w.performed_on:%Y-%m-%d %a}",
            "days_ago": (today - w.performed_on).days,
            "workout": w.name,
            "exercises": {k: ", ".join(v) for k, v in done.items()},
            **({"notes": w.notes[:200]} if w.notes else {}),
        }

    data: dict[str, Any] = {"total": len(found), "workouts": [view(w) for w in shown]}
    if exercise:
        history = await svc.exercise_history(ctx.session, exercise.id)
        if history.best:
            data["best_ever"] = {
                "set": show_set(history.best, units),
                "date": history.best_on,
            }
    about = exercise.name if exercise else a.muscle_group.value if a.muscle_group else None
    return ToolOutcome(
        data=data, summary="Looked up workouts" + (f" with {about}" if about else "")
    )


FITNESS_TOOLS = [
    Tool(
        "get_measurements",
        "The user's body measurements (weight, waist, biceps...): latest values, or one "
        "metric's change, lowest, highest and average over a period.",
        GetMeasurementsArgs,
        Permission.read,
        get_measurements,
    ),
    Tool(
        "get_workouts",
        "The user's workouts, newest first, optionally only one exercise or muscle group.",
        GetWorkoutsArgs,
        Permission.read,
        get_workouts,
    ),
    Tool(
        "log_measurement",
        "Record one body measurement the user took. Replaces that day's value.",
        LogMeasurementArgs,
        Permission.write,
        log_measurement,
    ),
    Tool(
        "log_exercise",
        "Record sets of one exercise the user did. Call it once per exercise, and again "
        "for sets with different reps or weight.",
        LogExerciseArgs,
        Permission.write,
        log_exercise,
    ),
]
