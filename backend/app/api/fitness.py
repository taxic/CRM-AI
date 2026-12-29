"""Health and fitness API. Values are in kg, cm, metres and seconds.

GET/PUT /api/fitness/settings                    display units
GET     /api/fitness/overview                    weight trend, last workout, usual days (?day=)
GET     /api/fitness/metrics                     every metric with its latest two values
POST    /api/fitness/metrics                     add your own metric
PATCH   /api/fitness/metrics/{id}                rename or hide
GET     /api/fitness/metrics/{id}/measurements   history, oldest first (?since=)
POST    /api/fitness/measurements                a day's measurements (replaces same-day values)
DELETE  /api/fitness/measurements/{id}
GET     /api/fitness/exercises                   the exercise list, with when each was last done
POST    /api/fitness/exercises
PATCH   /api/fitness/exercises/{id}              rename, regroup or hide
GET     /api/fitness/exercises/{id}/history      sessions, best set and progress
GET     /api/fitness/workouts                    newest first
POST    /api/fitness/workouts                    start one, or repeat one with copy_from
GET/PATCH/DELETE /api/fitness/workouts/{id}
GET     /api/fitness/workouts/{id}/last/{exercise_id}   the previous time, or null
POST    /api/fitness/workouts/{id}/sets
PATCH/DELETE     /api/fitness/sets/{id}
"""

import uuid
from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.entities import API_ACTOR, SessionDep
from app.schemas import fitness as s
from app.schemas.common import Page
from app.services import fitness as svc
from app.services import fitness_insights

router = APIRouter(prefix="/api/fitness", tags=["fitness"])


@router.get("/settings", response_model=s.FitnessSettings)
async def get_settings(session: SessionDep):
    return await svc.get_settings(session)


@router.put("/settings", response_model=s.FitnessSettings)
async def put_settings(session: SessionDep, body: s.FitnessSettings):
    result = await svc.save_settings(session, body)
    await session.commit()
    return result


@router.get("/overview", response_model=s.FitnessOverview)
async def get_overview(
    session: SessionDep,
    day: Annotated[date | None, Query(description="The user's today; default UTC")] = None,
):
    return await fitness_insights.overview(session, day or datetime.now(UTC).date())


@router.get("/metrics", response_model=list[s.MetricSummary])
async def list_metrics(session: SessionDep):
    return await svc.list_metrics(session)


@router.post("/metrics", response_model=s.MetricRead, status_code=201)
async def create_metric(session: SessionDep, body: s.MetricCreate):
    metric = await svc.create_metric(session, body, API_ACTOR)
    await session.commit()
    return metric


@router.patch("/metrics/{metric_id}", response_model=s.MetricRead)
async def update_metric(session: SessionDep, metric_id: uuid.UUID, body: s.MetricUpdate):
    metric = await svc.update_metric(session, metric_id, body, API_ACTOR)
    await session.commit()
    return metric


@router.get("/metrics/{metric_id}/measurements", response_model=list[s.MeasurementRead])
async def list_measurements(
    session: SessionDep, metric_id: uuid.UUID, since: Annotated[date | None, Query()] = None
):
    return await svc.list_measurements(session, metric_id, since)


@router.post("/measurements", response_model=list[s.MeasurementRead], status_code=201)
async def save_measurements(session: SessionDep, body: s.MeasurementsCreate):
    rows = await svc.save_measurements(session, body, API_ACTOR)
    await session.commit()
    return rows


@router.delete("/measurements/{measurement_id}", status_code=204)
async def delete_measurement(session: SessionDep, measurement_id: uuid.UUID) -> None:
    await svc.delete_measurement(session, measurement_id, API_ACTOR)
    await session.commit()


@router.get("/exercises", response_model=list[s.ExerciseSummary])
async def list_exercises(session: SessionDep):
    return await svc.list_exercises(session)


@router.post("/exercises", response_model=s.ExerciseRead, status_code=201)
async def create_exercise(session: SessionDep, body: s.ExerciseCreate):
    exercise = await svc.create_exercise(session, body, API_ACTOR)
    await session.commit()
    return exercise


@router.patch("/exercises/{exercise_id}", response_model=s.ExerciseRead)
async def update_exercise(session: SessionDep, exercise_id: uuid.UUID, body: s.ExerciseUpdate):
    exercise = await svc.update_exercise(session, exercise_id, body, API_ACTOR)
    await session.commit()
    return exercise


@router.get("/exercises/{exercise_id}/history", response_model=s.ExerciseHistory)
async def exercise_history(session: SessionDep, exercise_id: uuid.UUID):
    return await svc.exercise_history(session, exercise_id)


@router.get("/workouts", response_model=Page[s.WorkoutRead])
async def list_workouts(session: SessionDep, filters: Annotated[s.WorkoutFilters, Query()]):
    items, total = await svc.list_workouts(session, filters)
    return Page[s.WorkoutRead](
        items=[s.WorkoutRead.model_validate(w) for w in items],
        total=total,
        limit=filters.limit,
        offset=filters.offset,
    )


@router.post("/workouts", response_model=s.WorkoutRead, status_code=201)
async def create_workout(session: SessionDep, body: s.WorkoutCreate):
    workout = await svc.create_workout(session, body, API_ACTOR)
    await session.commit()
    return workout


@router.get("/workouts/{workout_id}", response_model=s.WorkoutDetail)
async def get_workout(session: SessionDep, workout_id: uuid.UUID):
    return await svc.workout_detail(session, workout_id)


@router.patch("/workouts/{workout_id}", response_model=s.WorkoutRead)
async def update_workout(session: SessionDep, workout_id: uuid.UUID, body: s.WorkoutUpdate):
    workout = await svc.update_workout(session, workout_id, body, API_ACTOR)
    await session.commit()
    return workout


@router.delete("/workouts/{workout_id}", status_code=204)
async def delete_workout(session: SessionDep, workout_id: uuid.UUID) -> None:
    await svc.delete_workout(session, workout_id, API_ACTOR)
    await session.commit()


@router.get("/workouts/{workout_id}/last/{exercise_id}", response_model=s.ExerciseSession | None)
async def last_time(session: SessionDep, workout_id: uuid.UUID, exercise_id: uuid.UUID):
    return await svc.last_session(session, exercise_id, await svc.get_workout(session, workout_id))


@router.post("/workouts/{workout_id}/sets", response_model=s.SetRead, status_code=201)
async def add_set(session: SessionDep, workout_id: uuid.UUID, body: s.SetCreate):
    row = await svc.add_set(session, workout_id, body, API_ACTOR)
    await session.commit()
    return row


@router.patch("/sets/{set_id}", response_model=s.SetRead)
async def update_set(session: SessionDep, set_id: uuid.UUID, body: s.SetUpdate):
    row = await svc.update_set(session, set_id, body, API_ACTOR)
    await session.commit()
    return row


@router.delete("/sets/{set_id}", status_code=204)
async def delete_set(session: SessionDep, set_id: uuid.UUID) -> None:
    await svc.delete_set(session, set_id, API_ACTOR)
    await session.commit()
