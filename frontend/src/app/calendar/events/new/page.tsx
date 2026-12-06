import Link from "next/link";
import { BackLink } from "@/components/BackLink";
import { EventForm } from "@/components/EventForm";
import { listProjects } from "@/lib/backend";
import { safeReturnPath } from "@/lib/forms";
import { dayKey, isDayKey, timeZoneNames } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";

export const dynamic = "force-dynamic";

export default async function NewEventPage({
  searchParams,
}: {
  searchParams: Promise<{ date?: string; return_to?: string }>;
}) {
  const params = await searchParams;
  const tz = await viewerTimeZone();
  const date = isDayKey(params.date) ? params.date : dayKey(new Date(), tz);
  const returnTo = safeReturnPath(params.return_to, `/calendar?date=${date}`);
  const projects = await listProjects();

  return (
    <>
      <div className="page-head">
        <div>
          <BackLink href={returnTo} />
          <h1>New event</h1>
        </div>
      </div>
      <section className="card">
        <EventForm
          event={{
            id: null,
            title: "",
            description: "",
            location: "",
            all_day: false,
            start_date: date,
            start_time: "09:00",
            end_date: date,
            end_time: "10:00",
            timezone: tz,
            recurrence_rule: null,
            status: "confirmed",
            project_id: "",
          }}
          projects={projects.ok ? projects.data.items : []}
          timeZones={timeZoneNames()}
          returnTo={returnTo}
        />
      </section>
    </>
  );
}
