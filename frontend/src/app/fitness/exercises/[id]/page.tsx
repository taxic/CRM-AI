import Link from "next/link";
import { notFound } from "next/navigation";
import { BackLink } from "@/components/BackLink";
import { TrendChart } from "@/components/TrendChart";
import { formatSet, getExerciseHistory, getUnits, measureScale, MUSCLE_LABELS, pastDay } from "@/lib/fitness";
import { dayKey, formatDay } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";
import { setExerciseHidden } from "../../actions";

export const dynamic = "force-dynamic";

const SHOWN = 50;

export default async function ExercisePage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ error?: string }>;
}) {
  const { id } = await params;
  const { error } = await searchParams;
  const today = dayKey(new Date(), await viewerTimeZone());
  const [units, res] = await Promise.all([getUnits(), getExerciseHistory(id)]);
  if (!res.ok && (res.status === 404 || res.status === 422)) notFound();
  if (!res.ok) return <p className="error card">{res.error}</p>;
  const { exercise, best, best_on, measure, progress, sessions } = res.data;
  const scale = measureScale(measure, units);

  return (
    <>
      <div className="page-head">
        <div>
          <BackLink href="/fitness/exercises" label="Exercises" />
          <h1>{exercise.name}</h1>
          <p className="muted">
            {[
              exercise.muscle_group ? MUSCLE_LABELS[exercise.muscle_group] : null,
              best && best_on ? `Best: ${formatSet(best, units)} (${pastDay(best_on, today)})` : "Not done yet",
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
      </div>
      {error ? <p className="error card">{error}</p> : null}

      {progress.length ? (
        <section className="card" aria-label="Progress">
          <h2>
            {scale.label} ({scale.unit})
          </h2>
          <TrendChart
            points={progress.map((p) => ({ day: p.performed_on, value: scale.convert(p.value) }))}
            unit={scale.unit}
            label={scale.label}
          />
        </section>
      ) : null}

      {sessions.length ? (
        <section className="card" aria-label="History">
          <h2>History</h2>
          <ul className="inbox-list">
            {sessions.slice(0, SHOWN).map((s) => (
              <li key={s.workout_id} className="inbox-row">
                <div className="inbox-main">
                  <Link href={`/fitness/workouts/${s.workout_id}`} className="inbox-title">
                    {formatDay(s.performed_on, { day: "numeric", month: "short", year: "numeric" })}
                  </Link>
                  <div className="task-meta small muted">{s.sets.map((x) => formatSet(x, units)).join(", ")}</div>
                </div>
              </li>
            ))}
          </ul>
          {sessions.length > SHOWN ? <p className="muted small">Showing the latest {SHOWN}.</p> : null}
        </section>
      ) : null}

      <form action={setExerciseHidden}>
        <input type="hidden" name="id" value={id} />
        <input type="hidden" name="hidden" value={exercise.archived ? "no" : "yes"} />
        <button className="button small">{exercise.archived ? "Show this exercise again" : "Hide this exercise"}</button>
        <span className="muted small"> {exercise.archived ? "" : "Its history is kept."}</span>
      </form>
    </>
  );
}
