import Form from "next/form";
import Link from "next/link";
import { notFound } from "next/navigation";
import { BackLink } from "@/components/BackLink";
import { DeleteButton } from "@/components/DeleteButton";
import { AddExerciseForm, AddSetForm, SetRow, WorkoutForm } from "@/components/FitnessForms";
import {
  formatSet,
  getExercises,
  getLastTime,
  getUnits,
  getWorkout,
  groupSets,
  pastDay,
  type ExerciseSession,
} from "@/lib/fitness";
import { dayKey, formatDay } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";
import { deleteWorkout } from "../../actions";

export const dynamic = "force-dynamic";

export default async function WorkoutPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ exercise?: string; error?: string }>;
}) {
  const { id } = await params;
  const query = await searchParams;
  const today = dayKey(new Date(), await viewerTimeZone());
  const [units, workoutRes, exercisesRes] = await Promise.all([getUnits(), getWorkout(id), getExercises()]);
  if (!workoutRes.ok && (workoutRes.status === 404 || workoutRes.status === 422)) notFound();
  if (!workoutRes.ok) return <p className="error card">{workoutRes.error}</p>;
  if (!exercisesRes.ok) return <p className="error card">{exercisesRes.error}</p>;

  const workout = workoutRes.data;
  const exercises = new Map(exercisesRes.data.map((e) => [e.id, e]));
  const lastTime: Record<string, ExerciseSession | null> = { ...workout.last_time };
  const groups = groupSets(workout.sets);
  // An exercise just picked below, with no sets yet.
  const picked = query.exercise ? exercises.get(query.exercise) : undefined;
  if (picked && !groups.some((g) => g.exerciseId === picked.id)) {
    const res = await getLastTime(id, picked.id);
    lastTime[picked.id] = res.ok ? res.data : null;
    groups.push({ exerciseId: picked.id, sets: [] });
  }
  const pickable = exercisesRes.data.filter((e) => !e.archived);
  const recent = pickable.filter((e) => e.last_done_on).sort((a, b) => (a.last_done_on! < b.last_done_on! ? 1 : -1));
  const left = workout.sets.filter((s) => !s.done).length;

  return (
    <>
      <div className="page-head">
        <div>
          <BackLink href="/fitness" />
          <h1>{workout.name}</h1>
          <p className="muted">
            {formatDay(workout.performed_on, { weekday: "long", day: "numeric", month: "long" })}
            {left ? ` · ${left} ${left === 1 ? "set" : "sets"} still to do` : ""}
          </p>
        </div>
      </div>
      {query.error ? <p className="error card">{query.error}</p> : null}

      {groups.map((g) => {
        const exercise = exercises.get(g.exerciseId);
        if (!exercise) return null;
        const last = lastTime[g.exerciseId];
        return (
          <section key={g.exerciseId} className="card" aria-label={exercise.name}>
            <h2>
              <Link href={`/fitness/exercises/${exercise.id}`} className="inbox-title">
                {exercise.name}
              </Link>
            </h2>
            {last ? (
              <p className="muted small">
                Last time ({pastDay(last.performed_on, today)}): {last.sets.map((s) => formatSet(s, units)).join(", ")}
              </p>
            ) : null}
            <ol className="set-list">
              {g.sets.map((s, i) => (
                <SetRow key={`${s.id}-${s.done}-${units}`} set={s} number={i + 1} exercise={exercise} units={units} workoutId={id} />
              ))}
            </ol>
            <AddSetForm
              exercise={exercise}
              units={units}
              workoutId={id}
              suggestion={last?.sets[g.sets.length] ?? g.sets[g.sets.length - 1] ?? null}
            />
          </section>
        );
      })}

      <section className="card" aria-label="Add an exercise">
        <h2>Add an exercise</h2>
        <Form action={`/fitness/workouts/${id}`} scroll={false} className="quick-add">
          <select name="exercise" aria-label="Exercise" required defaultValue="">
            <option value="" disabled>
              Choose an exercise
            </option>
            {recent.length ? (
              <optgroup label="Recent">
                {recent.slice(0, 8).map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.name}
                  </option>
                ))}
              </optgroup>
            ) : null}
            <optgroup label="All exercises">
              {pickable.map((e) => (
                <option key={e.id} value={e.id}>
                  {e.name}
                </option>
              ))}
            </optgroup>
          </select>
          <button className="button">Add to workout</button>
        </Form>
        <details className="more-fields">
          <summary>Not in the list?</summary>
          <AddExerciseForm workoutId={id} />
        </details>
      </section>

      <section className="card">
        <h2>Details</h2>
        <WorkoutForm workout={workout} today={today} />
      </section>
      <DeleteButton
        action={deleteWorkout}
        id={id}
        returnTo="/fitness"
        label="Delete workout"
        note="This also deletes its sets."
      />
    </>
  );
}
