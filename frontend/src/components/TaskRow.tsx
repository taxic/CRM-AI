import Link from "next/link";
import { setTaskStatus } from "@/app/tasks/actions";
import { PRIORITY_LABELS, TASK_STATUS_LABELS, type Task } from "@/lib/backend";
import { formatDue } from "@/lib/tasks";

export function TaskRow({
  task,
  tz,
  now,
  projectName,
  returnTo,
}: {
  task: Task;
  tz: string;
  now: Date;
  projectName?: string;
  returnTo: string;
}) {
  const done = task.status === "done";
  const overdue = !done && task.due_at !== null && new Date(task.due_at) < now;
  return (
    <li className={`task-row${done ? " done" : ""}`} data-testid="task-row">
      <form action={setTaskStatus}>
        <input type="hidden" name="id" value={task.id} />
        <input type="hidden" name="status" value={done ? "todo" : "done"} />
        <button
          className={`check${done ? " checked" : ""}`}
          aria-label={done ? `Mark "${task.title}" as not done` : `Complete "${task.title}"`}
          title={done ? "Mark as not done" : "Complete"}
        >
          {done ? "✓" : ""}
        </button>
      </form>
      <div className="task-main">
        <Link href={`/tasks/${task.id}?return_to=${encodeURIComponent(returnTo)}`} className="task-title">
          {task.title}
        </Link>
        <div className="task-meta small">
          {task.due_at ? (
            <span className={overdue ? "error" : "muted"}>{formatDue(task.due_at, tz, now)}</span>
          ) : null}
          {task.status !== "todo" && !done ? (
            <span className="pill">{TASK_STATUS_LABELS[task.status]}</span>
          ) : null}
          {task.priority === "high" || task.priority === "urgent" ? (
            <span className={`pill pill-${task.priority}`}>{PRIORITY_LABELS[task.priority]}</span>
          ) : null}
          {projectName ? <span className="muted">{projectName}</span> : null}
        </div>
      </div>
    </li>
  );
}
