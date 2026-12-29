"""Health and fitness operations: the only writer of the fitness tables.

Like the other services, these validate, record an activity entry and flush,
but never commit: the caller owns the transaction.
"""

import uuid
from collections.abc import Iterable
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, InvalidDataError, NotFoundError
from app.db.base import Base
from app.models import AppState, BodyMeasurement, BodyMetric, Exercise, Workout, WorkoutSet
from app.models.common import utcnow
from app.models.enums import ActivityAction, Actor, ExerciseKind
from app.schemas import fitness as s
from app.services import activity

SETTINGS_KEY = "fitness.settings"

# The numbers a set of each kind may record. Strength sets need reps; the
# others need at least one of theirs.
KIND_FIELDS: dict[ExerciseKind, tuple[str, ...]] = {
    ExerciseKind.strength: ("reps", "weight_kg"),
    ExerciseKind.cardio: ("duration_seconds", "distance_m"),
    ExerciseKind.timed: ("duration_seconds", "weight_kg"),
}
SET_FIELDS = ("reps", "weight_kg", "duration_seconds", "distance_m")


def _record(
    session: AsyncSession,
    actor: Actor,
    action: ActivityAction,
    entity_type: str,
    entity_id: uuid.UUID,
    summary: str,
    changes: dict[str, Any] | None = None,
) -> None:
    activity.record(
        session,
        actor=actor,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        summary=summary,
        changes={k: _plain(v) for k, v in (changes or {}).items()},
    )


def _plain(value: Any) -> Any:
    """Decimals as floats, for the JSON audit log."""
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return float(value) if hasattr(value, "as_tuple") else value


async def _get[M: Base](session: AsyncSession, model: type[M], ident: uuid.UUID, noun: str) -> M:
    obj = await session.get(model, ident)
    if obj is None:
        raise NotFoundError(f"{noun} {ident} not found")
    return obj


async def _check_name(
    session: AsyncSession, model: type, name: str, noun: str, except_id: uuid.UUID | None = None
) -> None:
    found = await session.scalar(select(model).where(func.lower(model.name) == name.lower()))
    if found is not None and found.id != except_id:
        hidden = " (hidden)" if found.archived else ""
        raise ConflictError(f"There is already {noun} called '{found.name}'{hidden}")


def _apply(obj: Base, values: dict[str, Any]) -> dict[str, list[Any]]:
    """Set the values; return what changed as {field: [old, new]}."""
    changes = {}
    for key, value in values.items():
        old = getattr(obj, key)
        if _plain(old) != value:
            changes[key] = [old, value]
            setattr(obj, key, value)
    return changes


# --- settings -----------------------------------------------------------------


async def get_settings(session: AsyncSession) -> s.FitnessSettings:
    state = await session.get(AppState, SETTINGS_KEY)
    return s.FitnessSettings.model_validate(state.value) if state else s.FitnessSettings()


async def save_settings(session: AsyncSession, data: s.FitnessSettings) -> s.FitnessSettings:
    values = {"value": data.model_dump(), "updated_at": utcnow()}
    await session.execute(
        insert(AppState)
        .values(key=SETTINGS_KEY, **values)
        .on_conflict_do_update(index_elements=["key"], set_=values)
    )
    return data


# --- metrics and measurements ---------------------------------------------------


async def list_metrics(session: AsyncSession) -> list[s.MetricSummary]:
    """Every metric with its two most recent measurements, hidden ones last."""
    metrics = await session.scalars(
        select(BodyMetric).order_by(BodyMetric.archived, BodyMetric.position, BodyMetric.name)
    )
    rank = (
        func.row_number()
        .over(partition_by=BodyMeasurement.metric_id, order_by=BodyMeasurement.measured_on.desc())
        .label("rank")
    )
    ranked = select(BodyMeasurement.id, rank).subquery()
    rows = await session.execute(
        select(BodyMeasurement, ranked.c.rank)
        .join(ranked, ranked.c.id == BodyMeasurement.id)
        .where(ranked.c.rank <= 2)
    )
    recent = {(m.metric_id, n): s.MeasurementRead.model_validate(m) for m, n in rows}
    return [
        s.MetricSummary(
            **s.MetricRead.model_validate(m).model_dump(),
            latest=recent.get((m.id, 1)),
            previous=recent.get((m.id, 2)),
        )
        for m in metrics
    ]


async def create_metric(session: AsyncSession, data: s.MetricCreate, actor: Actor) -> BodyMetric:
    await _check_name(session, BodyMetric, data.name, "a metric")
    metric = BodyMetric(**data.model_dump())
    session.add(metric)
    await session.flush()
    _record(
        session,
        actor,
        ActivityAction.created,
        "body_metric",
        metric.id,
        f"Created metric '{metric.name}'",
    )
    return metric


async def get_metric(session: AsyncSession, ident: uuid.UUID) -> BodyMetric:
    return await _get(session, BodyMetric, ident, "metric")


async def update_metric(
    session: AsyncSession, ident: uuid.UUID, data: s.MetricUpdate, actor: Actor
) -> BodyMetric:
    metric = await get_metric(session, ident)
    if data.name:
        await _check_name(session, BodyMetric, data.name, "a metric", ident)
    changes = _apply(metric, data.model_dump(exclude_unset=True))
    if changes:
        await session.flush()
        _record(
            session,
            actor,
            ActivityAction.updated,
            "body_metric",
            ident,
            f"Updated metric '{metric.name}'",
            changes,
        )
    return metric


async def list_measurements(
    session: AsyncSession, metric_id: uuid.UUID, since: date | None = None
) -> list[BodyMeasurement]:
    """One metric's measurements, oldest first."""
    await get_metric(session, metric_id)
    stmt = select(BodyMeasurement).where(BodyMeasurement.metric_id == metric_id)
    if since:
        stmt = stmt.where(BodyMeasurement.measured_on >= since)
    return list(await session.scalars(stmt.order_by(BodyMeasurement.measured_on)))


async def save_measurements(
    session: AsyncSession, data: s.MeasurementsCreate, actor: Actor
) -> list[BodyMeasurement]:
    """Save a day's measurements. A value already there for that day is replaced
    (the old one stays in the activity log)."""
    saved = []
    for item in data.items:
        metric = await session.get(BodyMetric, item.metric_id)
        if metric is None:
            raise InvalidDataError(f"metric_id: no metric with id {item.metric_id}")
        existing = await session.scalar(
            select(BodyMeasurement).where(
                BodyMeasurement.metric_id == metric.id,
                BodyMeasurement.measured_on == data.measured_on,
            )
        )
        if existing is None:
            row = BodyMeasurement(
                metric_id=metric.id, measured_on=data.measured_on, value=item.value, origin=actor
            )
            session.add(row)
            await session.flush()
            action, changes = ActivityAction.created, {"value": item.value}
        else:
            row = existing
            changes = _apply(row, {"value": item.value})
            await session.flush()
            action = ActivityAction.updated
        if changes:
            _record(
                session,
                actor,
                action,
                "body_measurement",
                row.id,
                f"Recorded {metric.name} for {data.measured_on}",
                changes,
            )
        saved.append(row)
    return saved


async def delete_measurement(session: AsyncSession, ident: uuid.UUID, actor: Actor) -> None:
    row = await _get(session, BodyMeasurement, ident, "measurement")
    metric = await get_metric(session, row.metric_id)
    await session.delete(row)
    await session.flush()
    _record(
        session,
        actor,
        ActivityAction.deleted,
        "body_measurement",
        ident,
        f"Deleted {metric.name} for {row.measured_on}",
        {"metric_id": row.metric_id, "measured_on": row.measured_on, "value": row.value},
    )


# --- exercises --------------------------------------------------------------------


async def list_exercises(session: AsyncSession) -> list[s.ExerciseSummary]:
    done = (
        select(
            WorkoutSet.exercise_id,
            func.max(Workout.performed_on).label("last"),
            func.count(Workout.id.distinct()).label("workouts"),
        )
        .join(Workout, Workout.id == WorkoutSet.workout_id)
        .where(WorkoutSet.done)
        .group_by(WorkoutSet.exercise_id)
        .subquery()
    )
    rows = await session.execute(
        select(Exercise, done.c.last, done.c.workouts)
        .outerjoin(done, done.c.exercise_id == Exercise.id)
        .order_by(Exercise.archived, func.lower(Exercise.name))
    )
    return [
        s.ExerciseSummary(
            **s.ExerciseRead.model_validate(e).model_dump(),
            last_done_on=last,
            workouts=count or 0,
        )
        for e, last, count in rows
    ]


async def create_exercise(session: AsyncSession, data: s.ExerciseCreate, actor: Actor) -> Exercise:
    await _check_name(session, Exercise, data.name, "an exercise")
    exercise = Exercise(**data.model_dump())
    session.add(exercise)
    await session.flush()
    _record(
        session,
        actor,
        ActivityAction.created,
        "exercise",
        exercise.id,
        f"Created exercise '{exercise.name}'",
    )
    return exercise


async def update_exercise(
    session: AsyncSession, ident: uuid.UUID, data: s.ExerciseUpdate, actor: Actor
) -> Exercise:
    exercise = await _get(session, Exercise, ident, "exercise")
    if data.name:
        await _check_name(session, Exercise, data.name, "an exercise", ident)
    changes = _apply(exercise, data.model_dump(exclude_unset=True))
    if changes:
        await session.flush()
        _record(
            session,
            actor,
            ActivityAction.updated,
            "exercise",
            ident,
            f"Updated exercise '{exercise.name}'",
            changes,
        )
    return exercise


async def _sessions(session: AsyncSession, exercise_id: uuid.UUID) -> list[s.ExerciseSession]:
    """Done sets of an exercise grouped by workout, newest first."""
    rows = await session.execute(
        select(WorkoutSet, Workout.performed_on)
        .join(Workout, Workout.id == WorkoutSet.workout_id)
        .where(WorkoutSet.exercise_id == exercise_id, WorkoutSet.done)
        .order_by(
            Workout.performed_on.desc(),
            Workout.created_at.desc(),
            Workout.id,
            WorkoutSet.position,
        )
    )
    out: list[s.ExerciseSession] = []
    for row, day in rows:
        if not out or out[-1].workout_id != row.workout_id:
            out.append(s.ExerciseSession(workout_id=row.workout_id, performed_on=day, sets=[]))
        out[-1].sets.append(s.SetRead.model_validate(row))
    return out


def _measure(kind: ExerciseKind, sets: Iterable[s.SetRead]) -> str:
    """What to compare: the heaviest weight, or reps when it is never weighted;
    distance, or time when no distance was recorded."""
    sets = list(sets)
    if kind == ExerciseKind.strength:
        return "weight_kg" if any(x.weight_kg for x in sets) else "reps"
    if kind == ExerciseKind.cardio:
        return "distance_m" if any(x.distance_m for x in sets) else "duration_seconds"
    return "duration_seconds"


async def exercise_history(session: AsyncSession, ident: uuid.UUID) -> s.ExerciseHistory:
    exercise = await _get(session, Exercise, ident, "exercise")
    sessions = await _sessions(session, ident)
    measure = _measure(exercise.kind, (x for ses in sessions for x in ses.sets))

    def score(x: s.SetRead) -> tuple[float, int]:
        # Equal weights are ranked by reps.
        return (getattr(x, measure) or 0, x.reps or 0)

    best, best_on = None, None
    by_day: dict[date, float] = {}
    for ses in reversed(sessions):  # oldest first, so a tie keeps the first time
        for x in ses.sets:
            value = getattr(x, measure)
            if value is None:
                continue
            by_day[ses.performed_on] = max(by_day.get(ses.performed_on, 0), value)
            if best is None or score(x) > score(best):
                best, best_on = x, ses.performed_on
    return s.ExerciseHistory(
        exercise=s.ExerciseRead.model_validate(exercise),
        measure=measure,
        best=best,
        best_on=best_on,
        progress=[s.ProgressPoint(performed_on=d, value=v) for d, v in by_day.items()],
        sessions=sessions,
    )


# --- workouts -----------------------------------------------------------------------


async def list_workouts(
    session: AsyncSession, filters: s.WorkoutFilters
) -> tuple[list[Workout], int]:
    total = (await session.execute(select(func.count(Workout.id)))).scalar_one()
    rows = await session.scalars(
        select(Workout)
        .order_by(Workout.performed_on.desc(), Workout.created_at.desc(), Workout.id)
        .limit(filters.limit)
        .offset(filters.offset)
    )
    return list(rows), total


async def get_workout(session: AsyncSession, ident: uuid.UUID) -> Workout:
    return await _get(session, Workout, ident, "workout")


async def workout_detail(session: AsyncSession, ident: uuid.UUID) -> s.WorkoutDetail:
    workout = await get_workout(session, ident)
    ids = {x.exercise_id for x in workout.sets}
    exercises = list(await session.scalars(select(Exercise).where(Exercise.id.in_(ids))))
    last_time = {}
    for exercise_id in ids:
        found = await last_session(session, exercise_id, workout)
        if found:
            last_time[exercise_id] = found
    return s.WorkoutDetail(
        **s.WorkoutRead.model_validate(workout).model_dump(),
        exercises=[s.ExerciseRead.model_validate(e) for e in exercises],
        last_time=last_time,
    )


async def last_session(
    session: AsyncSession, exercise_id: uuid.UUID, before: Workout
) -> s.ExerciseSession | None:
    """The latest time the exercise was done before a workout (which may be an
    earlier workout on the same day)."""
    workout = await session.scalar(
        select(Workout)
        .join(WorkoutSet, WorkoutSet.workout_id == Workout.id)
        .where(
            WorkoutSet.exercise_id == exercise_id,
            WorkoutSet.done,
            Workout.id != before.id,
            (Workout.performed_on < before.performed_on)
            | (
                (Workout.performed_on == before.performed_on)
                & (Workout.created_at < before.created_at)
            ),
        )
        .order_by(Workout.performed_on.desc(), Workout.created_at.desc())
        .limit(1)
    )
    if workout is None:
        return None
    return s.ExerciseSession(
        workout_id=workout.id,
        performed_on=workout.performed_on,
        sets=[
            s.SetRead.model_validate(x)
            for x in workout.sets
            if x.exercise_id == exercise_id and x.done
        ],
    )


async def create_workout(session: AsyncSession, data: s.WorkoutCreate, actor: Actor) -> Workout:
    name, sets = data.name, []
    if data.copy_from:
        source = await session.get(Workout, data.copy_from)
        if source is None:
            raise InvalidDataError(f"copy_from: no workout with id {data.copy_from}")
        name = name or source.name
        # What was really done, or the whole plan if nothing was ticked off.
        copied = [x for x in source.sets if x.done] or source.sets
        sets = [
            WorkoutSet(
                exercise_id=x.exercise_id,
                position=i,
                done=False,
                **{f: getattr(x, f) for f in SET_FIELDS},
            )
            for i, x in enumerate(copied, 1)
        ]
    workout = Workout(
        performed_on=data.performed_on,
        name=name or "Workout",
        notes=data.notes,
        origin=actor,
        sets=sets,
    )
    session.add(workout)
    await session.flush()
    _record(
        session,
        actor,
        ActivityAction.created,
        "workout",
        workout.id,
        f"Created workout '{workout.name}' for {workout.performed_on}",
        {"copied_from": data.copy_from} if data.copy_from else None,
    )
    return workout


async def update_workout(
    session: AsyncSession, ident: uuid.UUID, data: s.WorkoutUpdate, actor: Actor
) -> Workout:
    workout = await get_workout(session, ident)
    changes = _apply(workout, data.model_dump(exclude_unset=True))
    if changes:
        await session.flush()
        _record(
            session,
            actor,
            ActivityAction.updated,
            "workout",
            ident,
            f"Updated workout '{workout.name}': {', '.join(sorted(changes))}",
            changes,
        )
    return workout


async def delete_workout(session: AsyncSession, ident: uuid.UUID, actor: Actor) -> None:
    workout = await get_workout(session, ident)
    snapshot = s.WorkoutRead.model_validate(workout).model_dump(mode="json")
    await session.delete(workout)
    await session.flush()
    _record(
        session,
        actor,
        ActivityAction.deleted,
        "workout",
        ident,
        f"Deleted workout '{workout.name}' for {workout.performed_on}",
        snapshot,
    )


def _check_set(exercise: Exercise, values: dict[str, Any]) -> None:
    allowed = KIND_FIELDS[exercise.kind]
    wrong = [f for f in SET_FIELDS if values.get(f) is not None and f not in allowed]
    if wrong:
        raise InvalidDataError(
            f"{exercise.name} is a {exercise.kind.value} exercise: "
            f"it cannot have {', '.join(wrong)}"
        )
    if exercise.kind == ExerciseKind.strength and values.get("reps") is None:
        raise InvalidDataError(f"{exercise.name}: reps are needed")
    if exercise.kind == ExerciseKind.timed and values.get("duration_seconds") is None:
        raise InvalidDataError(f"{exercise.name}: a time is needed")
    if exercise.kind == ExerciseKind.cardio and not any(values.get(f) for f in allowed):
        raise InvalidDataError(f"{exercise.name}: a time or distance is needed")


async def add_set(
    session: AsyncSession, workout_id: uuid.UUID, data: s.SetCreate, actor: Actor
) -> WorkoutSet:
    workout = await get_workout(session, workout_id)
    exercise = await session.get(Exercise, data.exercise_id)
    if exercise is None:
        raise InvalidDataError(f"exercise_id: no exercise with id {data.exercise_id}")
    values = data.model_dump()
    _check_set(exercise, values)
    row = WorkoutSet(**values, position=max((x.position for x in workout.sets), default=0) + 1)
    workout.sets.append(row)
    await session.flush()
    _record(
        session,
        actor,
        ActivityAction.created,
        "workout_set",
        row.id,
        f"Added a set of {exercise.name} to '{workout.name}'",
        {"workout_id": workout_id, **values},
    )
    return row


async def update_set(
    session: AsyncSession, ident: uuid.UUID, data: s.SetUpdate, actor: Actor
) -> WorkoutSet:
    row = await _get(session, WorkoutSet, ident, "set")
    exercise = await _get(session, Exercise, row.exercise_id, "exercise")
    values = data.model_dump(exclude_unset=True)
    _check_set(exercise, {**{f: getattr(row, f) for f in SET_FIELDS}, **values})
    changes = _apply(row, values)
    if changes:
        await session.flush()
        _record(
            session,
            actor,
            ActivityAction.updated,
            "workout_set",
            ident,
            f"Updated a set of {exercise.name}",
            changes,
        )
    return row


async def delete_set(session: AsyncSession, ident: uuid.UUID, actor: Actor) -> None:
    row = await _get(session, WorkoutSet, ident, "set")
    exercise = await _get(session, Exercise, row.exercise_id, "exercise")
    snapshot = {f: getattr(row, f) for f in ("workout_id", "exercise_id", *SET_FIELDS, "done")}
    await session.delete(row)
    await session.flush()
    _record(
        session,
        actor,
        ActivityAction.deleted,
        "workout_set",
        ident,
        f"Deleted a set of {exercise.name}",
        snapshot,
    )
