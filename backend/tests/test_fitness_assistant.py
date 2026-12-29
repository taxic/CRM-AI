"""The assistant's health tools, its health context, and the overview for Today."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from .scripted_model import answer, call
from .test_assistant import assistant, ok, send  # noqa: F401  (assistant is a fixture)
from .test_fitness import F, add_set, get, measure, post, workout

pytestmark = pytest.mark.usefixtures("migrated_db")

TODAY = datetime.now(UTC).date()


def day(n: int) -> str:
    return (TODAY - timedelta(days=n)).isoformat()


def setup(client):
    ids = {
        "weight": post(client, "/metrics", name="Weight", dimension="mass")["id"],
        "waist": post(client, "/metrics", name="Waist", dimension="length")["id"],
        "left": post(client, "/metrics", name="Left biceps", dimension="length")["id"],
        "right": post(client, "/metrics", name="Right biceps", dimension="length")["id"],
    }
    for name, kind, group in (
        ("Bench press", "strength", "chest"),
        ("Squat", "strength", "legs"),
        ("Pull-up", "strength", "back"),
        ("Running", "cardio", None),
    ):
        ids[name] = post(client, "/exercises", name=name, kind=kind, muscle_group=group)["id"]
    return ids


def run(client, model, *calls):
    """Have the model make these calls; return the actions and tool results."""
    before = len(model.agent_requests)
    model.script = [*calls, answer("Done.")]
    body = ok(send(client, "hello"))
    results = [json.loads(r["messages"][-1]["content"]) for r in model.agent_requests[before + 1 :]]
    return body["actions"], results


def test_logs_a_measurement(assistant):  # noqa: F811
    client, model = assistant()
    ids = setup(client)
    [action], [result] = run(client, model, call("log_measurement", metric="weight", value=71.4))
    assert action["ok"] and action["summary"].startswith("Logged Weight 71.4 kg for ")
    assert result["logged"]["value"] == "71.4 kg"
    [row] = get(client, f"/metrics/{ids['weight']}/measurements")
    assert (row["value"], row["origin"]) == (71.4, "assistant")


def test_units_are_converted_or_refused(assistant):  # noqa: F811
    client, model = assistant()
    ids = setup(client)
    client.put(f"{F}/settings", json={"units": "imperial"})
    actions, results = run(
        client,
        model,
        call("log_measurement", metric="Weight", value=150, date=day(1)),  # user's setting: lb
        call("log_measurement", metric="Weight", value=70, unit="kilos", date=day(0)),
        call("log_measurement", metric="Waist", value=30, unit="kg"),
    )
    assert [a["ok"] for a in actions] == [True, True, False]
    assert "cm, in" in results[2]["error"]
    rows = get(client, f"/metrics/{ids['weight']}/measurements")
    assert [r["value"] for r in rows] == [68.039, 70]


def test_unclear_names_and_future_days_change_nothing(assistant):  # noqa: F811
    client, model = assistant()
    setup(client)
    actions, results = run(
        client,
        model,
        call("log_measurement", metric="biceps", value=30),
        call("log_measurement", metric="Weight", value=70, date=day(-2)),
        call("log_exercise", exercise="Bench pres machine", reps=8),
    )
    assert not any(a["ok"] for a in actions)
    assert "Left biceps, Right biceps" in results[0]["error"]
    assert "future" in results[1]["error"]
    assert "Bench press" in results[2]["error"] and "new_exercise" in results[2]["error"]
    assert get(client, "/workouts")["total"] == 0


def test_logs_exercise_into_one_workout(assistant):  # noqa: F811
    client, model = assistant()
    setup(client)
    actions, _ = run(
        client,
        model,
        call("log_exercise", exercise="bench press", sets=3, reps=8, weight=40),
        call("log_exercise", exercise="pull ups", reps=6),
        call("log_exercise", exercise="Running", distance=5, minutes=25.5),
        call("log_exercise", exercise="Face pull", reps=12, weight=10, new_exercise=True),
    )
    assert all(a["ok"] for a in actions), actions
    assert "Bench press: 3 sets of 8 x 40 kg" in actions[0]["summary"]
    [w] = get(client, "/workouts")["items"]
    assert w["origin"] == "assistant" and len(w["sets"]) == 6
    assert [x["reps"] for x in w["sets"]] == [8, 8, 8, 6, None, 12]
    assert (w["sets"][4]["distance_m"], w["sets"][4]["duration_seconds"]) == (5000, 1530)


def test_fills_in_planned_sets_first(assistant):  # noqa: F811
    client, model = assistant()
    ids = setup(client)
    first = workout(client, day(7))
    add_set(client, first, ids["Squat"], reps=5, weight_kg=60)
    workout(client, day(0), copy_from=first)
    run(client, model, call("log_exercise", exercise="Squat", sets=2, reps=5, weight=65))
    today = get(client, "/workouts")["items"][0]
    assert [(x["weight_kg"], x["done"]) for x in today["sets"]] == [(65, True), (65, True)]


def test_reads_figures_instead_of_leaving_them_to_the_model(assistant):  # noqa: F811
    client, model = assistant()
    ids = setup(client)
    for n, value in ((90, 80), (60, 79), (30, 77.5), (1, 76)):
        measure(client, ids["waist"], day(n), value)
    legs, chest = workout(client, day(9)), workout(client, day(2))
    add_set(client, legs, ids["Squat"], reps=5, weight_kg=60)
    add_set(client, legs, ids["Bench press"], reps=5, weight_kg=50)
    add_set(client, chest, ids["Bench press"], reps=8, weight_kg=40)
    _, [latest, waist, leg_days, bench] = run(
        client,
        model,
        call("get_measurements"),
        call("get_measurements", metric="Waist", start_date=day(60)),
        call("get_workouts", muscle_group="Leg"),
        call("get_workouts", exercise="bench press"),
    )
    assert latest["latest"] == [{"metric": "Waist", "value": "76 cm", "date": day(1)}]
    assert (waist["count"], waist["change"], waist["average"]) == (3, "-3 cm", "77.5 cm")
    assert waist["highest"]["value"] == "79 cm"
    assert leg_days["total"] == 1
    assert leg_days["workouts"][0]["days_ago"] == 9
    assert leg_days["workouts"][0]["exercises"] == {"Squat": "5 x 60 kg"}  # only the legs
    assert bench["total"] == 2
    assert bench["best_ever"] == {"set": "5 x 50 kg", "date": day(9)}


def test_context_has_a_summary_only_when_there_is_data(assistant):  # noqa: F811
    client, model = assistant()
    ids = setup(client)

    def prompt() -> str:
        model.script = [answer("Hi")]
        ok(send(client, "hello"))
        return model.agent_requests[-1]["messages"][0]["content"]

    assert "Health and training" not in prompt()
    measure(client, ids["weight"], day(30), 72)
    measure(client, ids["weight"], day(1), 70.5)
    for n in (0, 7, 14, 3):  # the same weekday three times, another once
        add_set(client, workout(client, day(n), name="Gym"), ids["Squat"], reps=5)
    text = prompt()
    assert f"Weight: 70.5 kg on {day(1)} (-1.5 kg since {day(30)})" in text
    assert f"Last workout: Gym on {day(0)} (Squat)" in text
    assert f"Usually trains on: {TODAY:%A}\n" in text


def test_overview(assistant):  # noqa: F811
    client, _ = assistant()
    ids = setup(client)
    empty = {"weight": None, "last_workout": None, "workouts_last_7_days": 0, "usual_days": []}
    assert get(client, f"/overview?day={day(0)}") == empty
    measure(client, ids["weight"], day(0), 70)
    # Planned but not done: not a workout yet.
    planned = add_set(client, workout(client, day(0)), ids["Squat"], reps=5, done=False)
    o = get(client, f"/overview?day={day(0)}")
    assert (o["weight"]["value_kg"], o["weight"]["change_kg"]) == (70, None)
    assert o["last_workout"] is None
    client.patch(f"{F}/sets/{planned['id']}", json={"done": True})
    o = get(client, f"/overview?day={day(0)}")
    assert o["last_workout"]["exercises"] == ["Squat"] and o["workouts_last_7_days"] == 1


def test_an_approval_keeps_the_day_and_unit_it_was_proposed_with(assistant):  # noqa: F811
    client, model = assistant(assistant_approval="always")
    ids = setup(client)
    run(client, model, call("log_measurement", metric="Weight", value=70))
    assert get(client, f"/metrics/{ids['weight']}/measurements") == []
    [approval] = client.get("/api/approvals").json()["items"]
    assert approval["summary"].startswith("Log Weight 70 kg for ")
    assert approval["arguments"]["unit"] == "kg" and approval["arguments"]["date"]
    client.put(f"{F}/settings", json={"units": "imperial"})
    ok(client.post(f"/api/approvals/{approval['id']}/approve"))
    [row] = get(client, f"/metrics/{ids['weight']}/measurements")
    assert (row["value"], row["measured_on"]) == (70, approval["arguments"]["date"])


def test_writes_off_leaves_only_reading(assistant):  # noqa: F811
    client, model = assistant([answer("Hi")], assistant_allow_writes=False)
    ok(send(client, "hello"))
    names = {t["function"]["name"] for t in model.agent_requests[0]["tools"]}
    assert {"get_measurements", "get_workouts"} <= names
    assert not {"log_measurement", "log_exercise"} & names
