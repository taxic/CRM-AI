"""Health and fitness: measurements, exercises and workouts through the API."""

from datetime import UTC, datetime, timedelta

import pytest

from .conftest import requires_db

pytestmark = requires_db

F = "/api/fitness"


def post(api, path, status=201, **body):
    res = api.post(f"{F}{path}", json=body)
    assert res.status_code == status, res.text
    return res.json()


def get(api, path):
    res = api.get(f"{F}{path}")
    assert res.status_code == 200, res.text
    return res.json()


@pytest.fixture
def weight(api):
    return post(api, "/metrics", name="Weight", dimension="mass")["id"]


@pytest.fixture
def bench(api):
    return post(api, "/exercises", name="Bench press", muscle_group="chest")["id"]


def measure(api, metric_id, day, value):
    items = [{"metric_id": metric_id, "value": value}]
    return post(api, "/measurements", measured_on=day, items=items)[0]


def workout(api, day, **body):
    return post(api, "/workouts", performed_on=day, **body)["id"]


def add_set(api, workout_id, exercise_id, status=201, **values):
    return post(api, f"/workouts/{workout_id}/sets", status, exercise_id=exercise_id, **values)


# --- measurements ---------------------------------------------------------------


def test_metrics_show_the_latest_two_values_by_date(api, weight):
    measure(api, weight, "2026-12-10", 71.4)
    measure(api, weight, "2026-12-01", 72.0)  # entered later, but older
    measure(api, weight, "2026-11-01", 73.5)
    [m] = get(api, "/metrics")
    assert (m["latest"]["value"], m["previous"]["value"]) == (71.4, 72.0)
    history = get(api, f"/metrics/{weight}/measurements")
    assert [x["value"] for x in history] == [73.5, 72.0, 71.4]
    recent = get(api, f"/metrics/{weight}/measurements?since=2026-12-01")
    assert len(recent) == 2


def test_measuring_again_the_same_day_replaces_and_is_audited(api, weight):
    first = measure(api, weight, "2026-12-10", 71.4)
    second = measure(api, weight, "2026-12-10", 70.9)
    assert first["id"] == second["id"]
    assert [x["value"] for x in get(api, f"/metrics/{weight}/measurements")] == [70.9]
    log = api.get("/api/activity", params={"entity_id": first["id"]}).json()["items"]
    assert log[0]["changes"]["value"] == [71.4, 70.9]


def test_one_bad_metric_saves_nothing(api, weight):
    missing = "00000000-0000-0000-0000-000000000000"
    items = [{"metric_id": weight, "value": 70}, {"metric_id": missing, "value": 1}]
    post(api, "/measurements", 422, measured_on="2026-12-10", items=items)
    assert get(api, f"/metrics/{weight}/measurements") == []


def test_bad_measurements_are_rejected(api, weight):
    future = (datetime.now(UTC).date() + timedelta(days=3)).isoformat()
    ok = {"metric_id": weight, "value": 70}
    post(api, "/measurements", 422, measured_on=future, items=[ok])
    post(api, "/measurements", 422, measured_on="2026-12-10", items=[{**ok, "value": -1}])
    post(api, "/measurements", 422, measured_on="2026-12-10", items=[ok, ok])
    post(api, "/measurements", 422, measured_on="2026-12-10", items=[])


def test_custom_metrics(api, weight):
    pulse = post(api, "/metrics", name="Resting pulse", dimension="other", unit="bpm")
    assert pulse["unit"] == "bpm"
    post(api, "/metrics", 422, name="Mood", dimension="other")
    post(api, "/metrics", 409, name="weight", dimension="mass")
    res = api.patch(f"{F}/metrics/{weight}", json={"archived": True})
    assert res.json()["archived"] is True
    # Hidden metrics go last and keep their data.
    assert [m["name"] for m in get(api, "/metrics")] == ["Resting pulse", "Weight"]


def test_delete_measurement(api, weight):
    row = measure(api, weight, "2026-12-10", 71.4)
    assert api.delete(f"{F}/measurements/{row['id']}").status_code == 204
    assert api.delete(f"{F}/measurements/{row['id']}").status_code == 404
    assert get(api, "/metrics")[0]["latest"] is None


def test_units_setting(api):
    assert get(api, "/settings") == {"units": "metric"}
    for units in ("imperial", "metric"):
        assert api.put(f"{F}/settings", json={"units": units}).json() == {"units": units}
        assert get(api, "/settings") == {"units": units}
    assert api.put(f"{F}/settings", json={"units": "stone"}).status_code == 422


# --- workouts -----------------------------------------------------------------------


def test_log_a_workout(api, bench):
    w = workout(api, "2026-12-10", name="Push day")
    a = add_set(api, w, bench, reps=8, weight_kg=40)
    b = add_set(api, w, bench, reps=6, weight_kg=42.5)
    assert (a["position"], b["position"]) == (1, 2)
    detail = get(api, f"/workouts/{w}")
    assert [x["weight_kg"] for x in detail["sets"]] == [40, 42.5]
    assert detail["exercises"][0]["name"] == "Bench press"
    assert detail["last_time"] == {}
    listed = get(api, "/workouts")
    assert (listed["total"], len(listed["items"][0]["sets"])) == (1, 2)


def test_sets_must_fit_the_exercise(api, bench):
    run = post(api, "/exercises", name="Running", kind="cardio")["id"]
    plank = post(api, "/exercises", name="Plank", kind="timed", muscle_group="core")["id"]
    w = workout(api, "2026-12-10")
    add_set(api, w, bench, 422, weight_kg=40)  # no reps
    add_set(api, w, bench, 422, reps=5, distance_m=100)
    add_set(api, w, run, 422, reps=5)
    add_set(api, w, run, 422)
    add_set(api, w, plank, 422, weight_kg=5)
    add_set(api, w, bench, reps=12)  # bodyweight
    add_set(api, w, run, duration_seconds=1500, distance_m=5000)
    row = add_set(api, w, plank, duration_seconds=60)
    # Clearing the only number is refused too.
    res = api.patch(f"{F}/sets/{row['id']}", json={"duration_seconds": None})
    assert res.status_code == 422


def test_edit_and_delete_a_set(api, bench):
    w = workout(api, "2026-12-10")
    row = add_set(api, w, bench, reps=8, weight_kg=40)
    res = api.patch(f"{F}/sets/{row['id']}", json={"reps": 9})
    assert (res.json()["reps"], res.json()["weight_kg"]) == (9, 40)
    assert api.delete(f"{F}/sets/{row['id']}").status_code == 204
    assert get(api, f"/workouts/{w}")["sets"] == []


def test_repeat_a_workout_counts_only_what_is_done(api, bench):
    first = workout(api, "2026-12-01", name="Push day")
    add_set(api, first, bench, reps=8, weight_kg=40)
    add_set(api, first, bench, reps=8, weight_kg=45)
    again = workout(api, "2026-12-08", copy_from=first)
    detail = get(api, f"/workouts/{again}")
    assert detail["name"] == "Push day"
    assert [(x["reps"], x["weight_kg"], x["done"]) for x in detail["sets"]] == [
        (8, 40, False),
        (8, 45, False),
    ]
    assert detail["last_time"][bench]["performed_on"] == "2026-12-01"
    # Nothing done yet, so the history still ends at the first workout.
    assert len(get(api, f"/exercises/{bench}/history")["sessions"]) == 1

    set_id = detail["sets"][0]["id"]
    api.patch(f"{F}/sets/{set_id}", json={"weight_kg": 47.5, "done": True})
    history = get(api, f"/exercises/{bench}/history")
    assert [len(x["sets"]) for x in history["sessions"]] == [1, 2]
    assert (history["best"]["weight_kg"], history["best_on"]) == (47.5, "2026-12-08")
    assert [p["value"] for p in history["progress"]] == [45, 47.5]
    [e] = get(api, "/exercises")
    assert (e["last_done_on"], e["workouts"]) == ("2026-12-08", 2)
    # Repeating copies what was really done.
    third = workout(api, "2026-12-09", copy_from=again)
    assert len(get(api, f"/workouts/{third}")["sets"]) == 1


def test_last_time_ignores_later_workouts(api, bench):
    for day, kg in (("2026-12-01", 40), ("2026-12-20", 60)):
        add_set(api, workout(api, day), bench, reps=5, weight_kg=kg)
    middle = workout(api, "2026-12-10")
    last = get(api, f"/workouts/{middle}/last/{bench}")
    assert last["sets"][0]["weight_kg"] == 40
    assert get(api, f"/workouts/{workout(api, '2026-11-01')}/last/{bench}") is None


def test_best_uses_reps_for_bodyweight_and_first_time_for_ties(api):
    pull = post(api, "/exercises", name="Pull-up", muscle_group="back")["id"]
    for day, reps in (("2026-12-01", 7), ("2026-12-03", 9), ("2026-12-05", 9)):
        add_set(api, workout(api, day), pull, reps=reps)
    history = get(api, f"/exercises/{pull}/history")
    assert (history["measure"], history["best"]["reps"], history["best_on"]) == (
        "reps",
        9,
        "2026-12-03",
    )


def test_update_and_delete_workout(api, bench):
    w = workout(api, "2026-12-10")
    add_set(api, w, bench, reps=8)
    res = api.patch(f"{F}/workouts/{w}", json={"name": "Legs", "notes": "Tired"})
    assert (res.json()["name"], res.json()["notes"]) == ("Legs", "Tired")
    assert api.delete(f"{F}/workouts/{w}").status_code == 204
    assert api.get(f"{F}/workouts/{w}").status_code == 404
    # The deletion log keeps what was in it.
    log = api.get("/api/activity", params={"entity_id": w}).json()["items"]
    assert log[0]["action"] == "deleted" and log[0]["changes"]["sets"][0]["reps"] == 8


def test_exercise_names_are_unique_and_editable(api, bench):
    post(api, "/exercises", 409, name="BENCH PRESS")
    res = api.patch(f"{F}/exercises/{bench}", json={"name": "Flat bench", "archived": True})
    assert (res.json()["name"], res.json()["archived"]) == ("Flat bench", True)
    assert api.patch(f"{F}/exercises/{bench}", json={"name": None}).status_code == 422
