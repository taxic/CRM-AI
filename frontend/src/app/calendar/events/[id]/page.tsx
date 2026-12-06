import Link from "next/link";
import { BackLink } from "@/components/BackLink";
import { deleteEvent } from "@/app/calendar/actions";
import { DeleteButton } from "@/components/DeleteButton";
import { EventForm } from "@/components/EventForm";
import { Reminders } from "@/components/Reminders";
import { getEvent, listProjects } from "@/lib/backend";
import { eventFormValues, safeReturnPath } from "@/lib/forms";
import { describeRule } from "@/lib/recurrence";
import { timeZoneNames } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";

export const dynamic = "force-dynamic";

export default async function EditEventPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ return_to?: string }>;
}) {
  const { id } = await params;
  const returnTo = safeReturnPath((await searchParams).return_to, "/calendar");
  const [eventRes, projects] = await Promise.all([getEvent(id), listProjects()]);

  if (!eventRes.ok) {
    return (
      <section className="card">
        <p className="error">
          {eventRes.status === 404 ? "This event no longer exists." : eventRes.error}
        </p>
        <Link href={returnTo}>Back</Link>
      </section>
    );
  }
  const event = eventRes.data;
  const repeats = describeRule(event.recurrence_rule);

  return (
    <>
      <div className="page-head">
        <div>
          <BackLink href={returnTo} />
          <h1>Edit event</h1>
          {repeats ? (
            <p className="muted small">
              {repeats}. Changes apply to every occurrence in the series.
            </p>
          ) : null}
        </div>
      </div>
      <section className="card">
        <EventForm
          event={{
            id: event.id,
            title: event.title,
            description: event.description ?? "",
            location: event.location ?? "",
            all_day: event.all_day,
            timezone: event.timezone,
            recurrence_rule: event.recurrence_rule,
            status: event.status,
            project_id: event.project_id ?? "",
            ...eventFormValues(event),
          }}
          projects={projects.ok ? projects.data.items : []}
          timeZones={timeZoneNames()}
          returnTo={returnTo}
        />
      </section>
      <Reminders
        entityType="event"
        entityId={event.id}
        tz={await viewerTimeZone()}
        hint="You get an automatic reminder before each upcoming occurrence (15 minutes by default; all-day events in the morning). Add your own below."
      />
      <DeleteButton
        action={deleteEvent}
        id={event.id}
        returnTo={returnTo}
        label={repeats ? "Delete series" : "Delete event"}
        note={
          repeats
            ? "This deletes every occurrence. Deleting is permanent and recorded in the activity log."
            : "Deleting is permanent. The deletion is recorded in the activity log."
        }
      />
    </>
  );
}
