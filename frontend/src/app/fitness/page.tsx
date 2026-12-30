import Link from "next/link";
import { AddMetricForm, MeasurementsForm } from "@/components/FitnessForms";
import {
  changeText,
  getExercises,
  getMetrics,
  getUnits,
  getWorkouts,
  metricNumber,
  metricUnit,
  pastDay,
  withUnit,
  workoutSummary,
} from "@/lib/fitness";
import { dayKey } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";
import { setUnits, startWorkout } from "./actions";

export const dynamic = "force-dynamic";

const PAGE_SIZE = 5;

export default async function FitnessPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; page?: string }>;
}) {
  const params = await searchParams;
  const page = Math.max(1, Math.floor(Number(params.page)) || 1);
  const today = dayKey(new Date(), await viewerTimeZone());
  const [units, metricsRes, workoutsRes, exercisesRes] = await Promise.all([
    getUnits(),
    getMetrics(),
    getWorkouts(PAGE_SIZE, (page - 1) * PAGE_SIZE),
    getExercises(),
  ]);
  const metrics = metricsRes.ok ? metricsRes.data : [];
  const active = metrics.filter((m) => !m.archived);
  const hidden = metrics.filter((m) => m.archived);
  const measured = active.filter((m) => m.latest);
  const workouts = workoutsRes.ok ? workoutsRes.data.items : [];
  const total = workoutsRes.ok ? workoutsRes.data.total : 0;
  const names = new Map(exercisesRes.ok ? exercisesRes.data.map((e) => [e.id, e.name]) : []);
  const last = page === 1 ? workouts.find((w) => w.sets.length > 0) : undefined;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Health</h1>
          <p className="muted">Your body measurements and workouts, and how they change.</p>
        </div>
        <form action={setUnits} className="tabs units" aria-label="Units">
          {(["metric", "imperial"] as const).map((u) => (
            <button key={u} name="units" value={u} className={u === units ? "tab active" : "tab"} aria-pressed={u === units}>
              {u === "metric" ? "kg, cm" : "lb, in"}
            </button>
          ))}
        </form>
      </div>
      {params.error ? <p className="error card">{params.error}</p> : null}

      <section className="card" aria-label="Measurements">
        <h2>Measurements</h2>
        {!metricsRes.ok ? (
          <p className="error">{metricsRes.error}</p>
        ) : (
          <>
            <MeasurementsForm metrics={active} units={units} today={today} />
            {measured.length ? (
              <div className="metric-tiles">
                {measured.map((m) =>
                  m.latest ? (
                    <Link key={m.id} href={`/fitness/metrics/${m.id}`} className="metric-tile" data-testid="metric">
                      <span className="muted small">{m.name}</span>
                      <strong>{withUnit(metricNumber(m, m.latest.value, units), metricUnit(m, units))}</strong>
                      <span className="muted small">
                        {changeText(m, units) ?? `Measured ${pastDay(m.latest.measured_on, today)}`}
                      </span>
                    </Link>
                  ) : null,
                )}
              </div>
            ) : null}
            <details className="more-fields">
              <summary>Add or restore a metric</summary>
              <AddMetricForm />
              {hidden.length ? (
                <p className="small muted">
                  Hidden:{" "}
                  {hidden.map((m, i) => (
                    <span key={m.id}>
                      {i ? ", " : ""}
                      <Link href={`/fitness/metrics/${m.id}`}>{m.name}</Link>
                    </span>
                  ))}
                </p>
              ) : null}
            </details>
          </>
        )}
      </section>

      <section className="card" aria-label="Workouts">
        <div className="card-head">
          <h2>Workouts</h2>
          <Link href="/fitness/exercises" className="small">
            All exercises
          </Link>
        </div>
        <div className="workout-start">
          <form action={startWorkout} className="quick-add" aria-label="Start a workout">
            <input name="name" placeholder="Name, such as Leg day" maxLength={200} aria-label="Workout name" />
            <button className="button primary">Start workout</button>
          </form>
          {last ? (
            <form action={startWorkout}>
              <input type="hidden" name="copy_from" value={last.id} />
              <button className="button">Repeat last workout ({last.name})</button>
            </form>
          ) : null}
        </div>
        {!workoutsRes.ok ? (
          <p className="error">{workoutsRes.error}</p>
        ) : workouts.length === 0 ? (
          <p className="muted">No workouts yet.</p>
        ) : (
          <ul className="inbox-list">
            {workouts.map((w) => (
              <li key={w.id} className="inbox-row" data-testid="workout">
                <div className="inbox-main">
                  <Link href={`/fitness/workouts/${w.id}`} className="inbox-title">
                    {w.name}
                  </Link>
                  <div className="task-meta small muted">
                    {pastDay(w.performed_on, today)} · {workoutSummary(w, names)}
                  </div>
                </div>
                {w.sets.length > 0 ? (
                  <form action={startWorkout}>
                    <input type="hidden" name="copy_from" value={w.id} />
                    <button className="button small" aria-label={`Repeat ${w.name}`}>
                      Repeat
                    </button>
                  </form>
                ) : null}
              </li>
            ))}
          </ul>
        )}
        {total > PAGE_SIZE ? (
          <p className="pager small">
            {page > 1 ? <Link href={`/fitness?page=${page - 1}`}>Newer</Link> : null}
            {page * PAGE_SIZE < total ? <Link href={`/fitness?page=${page + 1}`}>Older</Link> : null}
          </p>
        ) : null}
      </section>
    </>
  );
}
