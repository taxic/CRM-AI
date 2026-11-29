import Link from "next/link";
import { QuickAddTask } from "@/components/TaskForms";
import { TaskRow } from "@/components/TaskRow";
import { listProjects, listTasks, OPEN_TASK_STATUSES, type Task } from "@/lib/backend";
import { GROUP_LABELS, groupTasks, type TaskGroup } from "@/lib/tasks";
import { viewerTimeZone } from "@/lib/timezone";

export const dynamic = "force-dynamic";

type View = "open" | "done";

export default async function TasksPage({
  searchParams,
}: {
  searchParams: Promise<{ view?: string; q?: string }>;
}) {
  const params = await searchParams;
  const view: View = params.view === "done" ? "done" : "open";
  const q = params.q?.trim() || undefined;
  const tz = await viewerTimeZone();
  const now = new Date();

  const [tasksRes, projectsRes] = await Promise.all([
    listTasks({
      status: view === "done" ? ["done"] : OPEN_TASK_STATUSES,
      q,
      limit: "200",
    }),
    listProjects(),
  ]);
  const projects = projectsRes.ok ? projectsRes.data.items : [];
  const projectNames = new Map(projects.map((p) => [p.id, p.name]));
  const returnTo = `/tasks${view === "done" ? "?view=done" : ""}`;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Tasks</h1>
          <p className="muted">Work to be done. Tasks have due dates; events live on the calendar.</p>
        </div>
        <form className="search" role="search">
          {view === "done" ? <input type="hidden" name="view" value="done" /> : null}
          <input name="q" defaultValue={q} placeholder="Search tasks" aria-label="Search tasks" />
        </form>
      </div>

      <div className="tabs" role="tablist">
        <Link href={`/tasks${q ? `?q=${encodeURIComponent(q)}` : ""}`} className={view === "open" ? "tab active" : "tab"}>
          Open
        </Link>
        <Link
          href={`/tasks?view=done${q ? `&q=${encodeURIComponent(q)}` : ""}`}
          className={view === "done" ? "tab active" : "tab"}
        >
          Done
        </Link>
      </div>

      {view === "open" ? (
        <section className="card">
          <QuickAddTask timezone={tz} projects={projects} />
        </section>
      ) : null}

      {!tasksRes.ok ? (
        <section className="card">
          <p className="error">{tasksRes.error}</p>
        </section>
      ) : view === "open" ? (
        <OpenTasks tasks={tasksRes.data.items} total={tasksRes.data.total} {...{ tz, now, projectNames, returnTo }} />
      ) : (
        <section className="card">
          <h2>Done</h2>
          <TaskList
            tasks={[...tasksRes.data.items].sort((a, b) =>
              (b.completed_at ?? "").localeCompare(a.completed_at ?? ""),
            )}
            {...{ tz, now, projectNames, returnTo }}
            empty="Nothing completed yet."
          />
        </section>
      )}
    </>
  );
}

interface ListProps {
  tz: string;
  now: Date;
  projectNames: Map<string, string>;
  returnTo: string;
}

function OpenTasks({ tasks, total, ...props }: ListProps & { tasks: Task[]; total: number }) {
  if (!tasks.length) {
    return (
      <section className="card">
        <p className="muted">No open tasks. Add one above.</p>
      </section>
    );
  }
  const groups = groupTasks(tasks, props.now, props.tz);
  return (
    <>
      {(Object.keys(GROUP_LABELS) as TaskGroup[]).map((g) =>
        groups[g].length ? (
          <section className="card" key={g} data-testid={`group-${g}`}>
            <h2>
              {GROUP_LABELS[g]} <span className="muted small">{groups[g].length}</span>
            </h2>
            <TaskList tasks={groups[g]} {...props} />
          </section>
        ) : null,
      )}
      {total > tasks.length ? (
        <p className="muted small">Showing the first {tasks.length} of {total} open tasks.</p>
      ) : null}
    </>
  );
}

function TaskList({ tasks, empty, ...props }: ListProps & { tasks: Task[]; empty?: string }) {
  if (!tasks.length) return <p className="muted">{empty}</p>;
  return (
    <ul className="task-list">
      {tasks.map((t) => (
        <TaskRow
          key={t.id}
          task={t}
          tz={props.tz}
          now={props.now}
          projectName={t.project_id ? props.projectNames.get(t.project_id) : undefined}
          returnTo={props.returnTo}
        />
      ))}
    </ul>
  );
}
