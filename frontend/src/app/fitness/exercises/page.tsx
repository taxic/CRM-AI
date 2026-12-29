import Link from "next/link";
import { BackLink } from "@/components/BackLink";
import { AddExerciseForm } from "@/components/FitnessForms";
import { getExercises, MUSCLE_LABELS, pastDay } from "@/lib/fitness";
import { dayKey } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";

export const dynamic = "force-dynamic";

export default async function ExercisesPage() {
  const today = dayKey(new Date(), await viewerTimeZone());
  const res = await getExercises();
  return (
    <>
      <div className="page-head">
        <div>
          <BackLink href="/fitness" />
          <h1>Exercises</h1>
          <p className="muted">Open one to see its history, best set and progress.</p>
        </div>
      </div>
      <section className="card">
        <AddExerciseForm />
      </section>
      <section className="card">
        {!res.ok ? (
          <p className="error">{res.error}</p>
        ) : (
          <ul className="inbox-list">
            {res.data.map((e) => (
              <li key={e.id} className={e.archived ? "inbox-row disabled" : "inbox-row"} data-testid="exercise">
                <div className="inbox-main">
                  <Link href={`/fitness/exercises/${e.id}`} className="inbox-title">
                    {e.name}
                  </Link>
                  <div className="task-meta small muted">
                    {[
                      e.kind === "cardio" ? "Cardio" : e.muscle_group ? MUSCLE_LABELS[e.muscle_group] : null,
                      e.last_done_on ? `last done ${pastDay(e.last_done_on, today)}` : "not done yet",
                      e.archived ? "hidden" : null,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
