import Link from "next/link";
import { BackLink } from "@/components/BackLink";
import { deleteTask } from "@/app/tasks/actions";
import { DeleteButton } from "@/components/DeleteButton";
import { Reminders } from "@/components/Reminders";
import { EditTaskForm } from "@/components/TaskForms";
import { getTask, listProjects } from "@/lib/backend";
import { safeReturnPath } from "@/lib/forms";
import { dueFormValues } from "@/lib/tasks";
import { formatInstant } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";

export const dynamic = "force-dynamic";

export default async function TaskPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ return_to?: string }>;
}) {
  const { id } = await params;
  const returnTo = safeReturnPath((await searchParams).return_to, "/tasks");
  const tz = await viewerTimeZone();
  const [taskRes, projectsRes] = await Promise.all([getTask(id), listProjects()]);

  if (!taskRes.ok) {
    return (
      <section className="card">
        <p className="error">{taskRes.status === 404 ? "This task no longer exists." : taskRes.error}</p>
        <Link href={returnTo}>Back</Link>
      </section>
    );
  }
  const task = taskRes.data;

  return (
    <>
      <div className="page-head">
        <div>
          <BackLink href={returnTo} />
          <h1>Edit task</h1>
          <p className="muted small">
            Created {formatInstant(task.created_at, tz, { dateStyle: "medium", timeStyle: "short" })}
            {task.completed_at
              ? ` · completed ${formatInstant(task.completed_at, tz, { dateStyle: "medium", timeStyle: "short" })}`
              : ""}
            {task.origin !== "user" ? ` · created by ${task.origin}` : ""}
          </p>
        </div>
      </div>
      <section className="card">
        <EditTaskForm
          task={{
            id: task.id,
            title: task.title,
            description: task.description ?? "",
            status: task.status,
            priority: task.priority,
            project_id: task.project_id ?? "",
            ...dueFormValues(task.due_at, tz),
          }}
          timezone={tz}
          projects={projectsRes.ok ? projectsRes.data.items : []}
          returnTo={returnTo}
        />
      </section>
      <Reminders
        entityType="task"
        entityId={task.id}
        tz={tz}
        hint="Open tasks with a due time get an automatic reminder (an hour before by default; tasks due on a date, in the morning). Add your own below."
      />
      <DeleteButton
        action={deleteTask}
        id={task.id}
        returnTo={returnTo}
        label="Delete task"
        note="Deleting is permanent. The deletion is recorded in the activity log."
      />
    </>
  );
}
