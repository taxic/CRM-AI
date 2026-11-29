"use client";

import { useActionState } from "react";
import { createTask, updateTask, type FormState } from "@/app/tasks/actions";
import {
  PRIORITY_LABELS,
  TASK_STATUS_LABELS,
  type Priority,
  type Project,
  type TaskStatus,
} from "@/lib/backend";

const initial: FormState = { error: null };

export function QuickAddTask({ timezone, projects }: { timezone: string; projects: Project[] }) {
  const [state, action, pending] = useActionState(createTask, initial);
  return (
    <form action={action} className="quick-add" aria-label="Add a task">
      <input type="hidden" name="timezone" value={timezone} />
      <input name="title" placeholder="Add a task…" required maxLength={500} aria-label="Title" />
      <input type="date" name="due_date" aria-label="Due date" />
      <input type="time" name="due_time" aria-label="Due time (optional)" />
      <select name="priority" defaultValue="normal" aria-label="Priority">
        {Object.entries(PRIORITY_LABELS).map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
      {projects.length ? (
        <select name="project_id" defaultValue="" aria-label="Project">
          <option value="">No project</option>
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      ) : null}
      <button className="button primary" disabled={pending}>
        {pending ? "Adding…" : "Add"}
      </button>
      {state.error ? <p className="error form-error">{state.error}</p> : null}
    </form>
  );
}

export interface TaskFormValues {
  id: string;
  title: string;
  description: string;
  status: TaskStatus;
  priority: Priority;
  due_date: string;
  due_time: string;
  project_id: string;
}

export function EditTaskForm({
  task,
  timezone,
  projects,
  returnTo,
}: {
  task: TaskFormValues;
  timezone: string;
  projects: Project[];
  returnTo: string;
}) {
  const [state, action, pending] = useActionState(updateTask, initial);
  return (
    <form action={action} className="form">
      <input type="hidden" name="id" value={task.id} />
      <input type="hidden" name="timezone" value={timezone} />
      <input type="hidden" name="return_to" value={returnTo} />
      <label>
        Title
        <input name="title" defaultValue={task.title} required maxLength={500} />
      </label>
      <label>
        Notes
        <textarea name="description" defaultValue={task.description} rows={4} />
      </label>
      <div className="form-row">
        <label>
          Status
          <select name="status" defaultValue={task.status}>
            {Object.entries(TASK_STATUS_LABELS).map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label>
          Priority
          <select name="priority" defaultValue={task.priority}>
            {Object.entries(PRIORITY_LABELS).map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label>
          Project
          <select name="project_id" defaultValue={task.project_id}>
            <option value="">No project</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="form-row">
        <label>
          Due date
          <input type="date" name="due_date" defaultValue={task.due_date} />
        </label>
        <label>
          Due time <span className="muted small">(optional, {timezone})</span>
          <input type="time" name="due_time" defaultValue={task.due_time} />
        </label>
      </div>
      {state.error ? <p className="error">{state.error}</p> : null}
      <div className="form-actions">
        <button className="button primary" disabled={pending}>
          {pending ? "Saving…" : "Save"}
        </button>
      </div>
    </form>
  );
}
