import Link from "next/link";
import { formatQuantity, pastDay, unitLabel, weightTrend, type FitnessOverview, type Units } from "@/lib/fitness";
import type { Result } from "@/lib/backend";

/** Today's health card: latest weight with its trend, and the last workout. */
export function HealthCard({
  overview,
  units,
  today,
}: {
  overview: Result<FitnessOverview>;
  units: Units;
  today: string;
}) {
  return (
    <section className="card" aria-label="Health">
      <div className="card-head">
        <h2>Health</h2>
        <Link href="/fitness" className="button small">
          Log health
        </Link>
      </div>
      {overview.ok ? (
        <Overview data={overview.data} units={units} today={today} />
      ) : (
        <p className="error">{overview.error}</p>
      )}
    </section>
  );
}

function Overview({ data, units, today }: { data: FitnessOverview; units: Units; today: string }) {
  const { weight, last_workout: workout } = data;
  if (!weight && !workout) return <p className="muted">Log your weight or a workout to see it here.</p>;
  return (
    <ul className="agenda">
      {weight ? (
        <li>
          <Link href={`/fitness/metrics/${weight.metric_id}`}>
            {weight.name}: {formatQuantity("mass", weight.value_kg, units)} {unitLabel("mass", units)}
          </Link>
          <span className="muted small">
            {" "}
            {[pastDay(weight.measured_on, today), weightTrend(weight, units)].filter(Boolean).join(", ")}
          </span>
        </li>
      ) : null}
      {workout ? (
        <li>
          <Link href={`/fitness/workouts/${workout.id}`}>Last workout: {workout.name}</Link>
          <span className="muted small"> {pastDay(workout.performed_on, today)}</span>
        </li>
      ) : null}
    </ul>
  );
}
