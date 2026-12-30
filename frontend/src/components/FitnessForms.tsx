"use client";

import { useActionState, useState } from "react";
import {
  addSet,
  createExercise,
  createMetric,
  saveMeasurements,
  updateSet,
  updateWorkout,
  type FormState,
} from "@/app/fitness/actions";
import {
  KIND_LABELS,
  metricUnit,
  MUSCLE_LABELS,
  setInputs,
  unitLabel,
  type Exercise,
  type Metric,
  type SetValues,
  type Units,
  type Workout,
  type WorkoutSet,
} from "@/lib/fitness";

const initial: FormState = { error: null, saved: 0, fields: {} };

const Problem = ({ state }: { state: FormState }) =>
  state.error ? (
    <p className="error form-error" role="alert">
      {state.error}
    </p>
  ) : null;

/** Several measurements at once; only the ones filled in are saved. */
export function MeasurementsForm({ metrics, units, today }: { metrics: Metric[]; units: Units; today: string }) {
  const [state, action, pending] = useActionState(saveMeasurements, initial);
  const field = (m: Metric) => (
    <label key={m.id}>
      {m.name}
      <span className="unit-input">
        <input
          name={`metric_${m.id}`}
          inputMode="decimal"
          autoComplete="off"
          defaultValue={state.fields[`metric_${m.id}`]}
        />
        <span className="unit">{metricUnit(m, units)}</span>
      </span>
    </label>
  );
  return (
    <form key={state.saved} action={action} className="form" aria-label="Log measurements">
      <input type="hidden" name="units" value={units} />
      <div className="number-grid">
        <label>
          Date
          <input type="date" name="measured_on" required max={today} defaultValue={state.fields.measured_on ?? today} />
        </label>
        {metrics.slice(0, 1).map(field)}
      </div>
      {metrics.length > 1 ? (
        <details className="more-fields">
          <summary>More measurements</summary>
          <div className="number-grid">{metrics.slice(1).map(field)}</div>
        </details>
      ) : null}
      <div className="form-actions">
        <button className="button primary" disabled={pending}>
          {pending ? "Saving…" : "Save"}
        </button>
        {state.saved && !state.error ? (
          <span className="muted small" role="status">
            Saved
          </span>
        ) : null}
      </div>
      <Problem state={state} />
    </form>
  );
}

export function AddMetricForm() {
  const [state, action, pending] = useActionState(createMetric, initial);
  const [dimension, setDimension] = useState("length");
  return (
    <form key={state.saved} action={action} className="quick-add" aria-label="Add a metric">
      <input
        name="name"
        placeholder="Name, such as Neck"
        required
        maxLength={100}
        aria-label="Name"
        defaultValue={state.fields.name}
      />
      <select name="dimension" aria-label="Measured in" value={dimension} onChange={(e) => setDimension(e.target.value)}>
        <option value="length">Length</option>
        <option value="mass">Weight</option>
        <option value="percent">Percent</option>
        <option value="other">Other unit</option>
      </select>
      {dimension === "other" ? (
        <input
          name="unit"
          placeholder="Unit, such as bpm"
          required
          maxLength={20}
          aria-label="Unit"
          defaultValue={state.fields.unit}
        />
      ) : null}
      <button className="button" disabled={pending}>
        {pending ? "Adding…" : "Add metric"}
      </button>
      <Problem state={state} />
    </form>
  );
}

/** `workoutId`: adding from a workout, which then continues with the new exercise. */
export function AddExerciseForm({ workoutId }: { workoutId?: string }) {
  const [state, action, pending] = useActionState(createExercise, initial);
  return (
    <form key={state.saved} action={action} className="quick-add" aria-label="Create an exercise">
      {workoutId ? <input type="hidden" name="workout_id" value={workoutId} /> : null}
      <input
        name="name"
        placeholder="Exercise name"
        required
        maxLength={100}
        aria-label="Exercise name"
        defaultValue={state.fields.name}
      />
      <select name="kind" aria-label="Type">
        {Object.entries(KIND_LABELS).map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
      <select name="muscle_group" aria-label="Muscle group">
        <option value="">No muscle group</option>
        {Object.entries(MUSCLE_LABELS).map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
      <button className="button" disabled={pending}>
        {pending ? "Adding…" : "Create exercise"}
      </button>
      <Problem state={state} />
    </form>
  );
}

export function WorkoutForm({ workout, today }: { workout: Workout; today: string }) {
  const [state, action, pending] = useActionState(updateWorkout, initial);
  return (
    <form action={action} className="form" aria-label="Workout details">
      <input type="hidden" name="id" value={workout.id} />
      <div className="form-row">
        <label>
          Name
          <input name="name" required maxLength={200} defaultValue={state.fields.name ?? workout.name} />
        </label>
        <label>
          Date
          <input
            type="date"
            name="performed_on"
            required
            max={today}
            defaultValue={state.fields.performed_on ?? workout.performed_on}
          />
        </label>
      </div>
      <label>
        Notes
        <textarea name="notes" rows={2} maxLength={20000} defaultValue={state.fields.notes ?? workout.notes ?? ""} />
      </label>
      <div className="form-actions">
        <button className="button" disabled={pending}>
          {pending ? "Saving…" : "Save details"}
        </button>
        {state.saved && !state.error ? (
          <span className="muted small" role="status">
            Saved
          </span>
        ) : null}
      </div>
      <Problem state={state} />
    </form>
  );
}

type Inputs = ReturnType<typeof setInputs>;

function SetFields({ exercise, units, values }: { exercise: Exercise; units: Units; values: Partial<Inputs> }) {
  const field = (name: keyof Inputs, label: string, unit: string, whole = false) => (
    <span className={whole ? "unit-input" : "unit-input wide"} key={name}>
      <input
        name={name}
        inputMode={whole ? "numeric" : "decimal"}
        autoComplete="off"
        aria-label={label}
        defaultValue={values[name]}
      />
      <span className="unit">{unit}</span>
    </span>
  );
  const weight = field("weight", "Weight", unitLabel("mass", units));
  const time = [field("minutes", "Minutes", "min", true), field("seconds", "Seconds", "s", true)];
  if (exercise.kind === "strength") return [field("reps", "Reps", "reps", true), weight];
  if (exercise.kind === "timed") return [...time, weight];
  return [field("distance", "Distance", unitLabel("distance", units)), ...time];
}

function SetHidden({ exercise, units, workoutId }: { exercise: Exercise; units: Units; workoutId: string }) {
  return (
    <>
      <input type="hidden" name="workout_id" value={workoutId} />
      <input type="hidden" name="kind" value={exercise.kind} />
      <input type="hidden" name="units" value={units} />
    </>
  );
}

/** One set of a workout, editable in place. */
export function SetRow({
  set,
  number,
  exercise,
  units,
  workoutId,
}: {
  set: WorkoutSet;
  number: number;
  exercise: Exercise;
  units: Units;
  workoutId: string;
}) {
  const [state, action, pending] = useActionState(updateSet, initial);
  return (
    <li className={set.done ? "set-row done" : "set-row"} data-testid="set">
      <form action={action} className="set-form" aria-label={`Set ${number}`}>
        <SetHidden exercise={exercise} units={units} workoutId={workoutId} />
        <input type="hidden" name="id" value={set.id} />
        <span className="set-number">{number}</span>
        <SetFields exercise={exercise} units={units} values={{ ...setInputs(set, units), ...state.fields }} />
        <button className={set.done ? "button" : "button primary"} disabled={pending}>
          {set.done ? "Save" : "Done"}
        </button>
        <button
          className="button danger"
          name="intent"
          value="delete"
          disabled={pending}
          aria-label={`Remove set ${number}`}
          title="Remove"
        >
          ×
        </button>
        <Problem state={state} />
      </form>
    </li>
  );
}

/** Add the next set, prefilled with `suggestion` (the previous set, or last time's). */
export function AddSetForm({
  exercise,
  units,
  workoutId,
  suggestion,
}: {
  exercise: Exercise;
  units: Units;
  workoutId: string;
  suggestion: SetValues | null;
}) {
  const [state, action, pending] = useActionState(addSet, initial);
  return (
    <form key={state.saved} action={action} className="set-form add-set" aria-label={`Add a set of ${exercise.name}`}>
      <SetHidden exercise={exercise} units={units} workoutId={workoutId} />
      <input type="hidden" name="exercise_id" value={exercise.id} />
      <span className="set-number">+</span>
      <SetFields exercise={exercise} units={units} values={{ ...setInputs(suggestion, units), ...state.fields }} />
      <button className="button primary" disabled={pending}>
        {pending ? "Saving…" : "Add set"}
      </button>
      <Problem state={state} />
    </form>
  );
}
