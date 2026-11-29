"use client";

import { useActionState, useState } from "react";
import { saveEvent, type FormState } from "@/app/calendar/actions";
import { EVENT_STATUS_LABELS, type EventStatus, type Project } from "@/lib/backend";
import { parseRule, REPEAT_LABELS, type RepeatPreset } from "@/lib/recurrence";

export interface EventFormValues {
  id: string | null;
  title: string;
  description: string;
  location: string;
  all_day: boolean;
  start_date: string;
  start_time: string;
  end_date: string;
  end_time: string;
  timezone: string;
  recurrence_rule: string | null;
  status: EventStatus;
  project_id: string;
}

const initial: FormState = { error: null };

export function EventForm({
  event,
  projects,
  timeZones,
  returnTo,
}: {
  event: EventFormValues;
  projects: Project[];
  timeZones: string[];
  returnTo: string;
}) {
  const [state, action, pending] = useActionState(saveEvent, initial);
  const [allDay, setAllDay] = useState(event.all_day);
  const parsed = parseRule(event.recurrence_rule);
  const [repeat, setRepeat] = useState<RepeatPreset>(parsed.preset);
  const presets = (Object.keys(REPEAT_LABELS) as RepeatPreset[]).filter(
    (p) => p !== "custom" || parsed.preset === "custom",
  );
  const zones = timeZones.includes(event.timezone) ? timeZones : [event.timezone, ...timeZones];

  return (
    <form action={action} className="form">
      {event.id ? <input type="hidden" name="id" value={event.id} /> : null}
      <input type="hidden" name="return_to" value={returnTo} />
      {parsed.preset === "custom" ? (
        <input type="hidden" name="existing_rule" value={parsed.rule ?? ""} />
      ) : null}
      <label>
        Title
        <input name="title" defaultValue={event.title} required maxLength={500} />
      </label>
      <label className="checkbox">
        <input
          type="checkbox"
          name="all_day"
          checked={allDay}
          onChange={(e) => setAllDay(e.target.checked)}
        />
        All day
      </label>
      <div className="form-row">
        <label>
          Starts
          <input type="date" name="start_date" defaultValue={event.start_date} required />
        </label>
        {allDay ? null : (
          <label>
            Time
            <input type="time" name="start_time" defaultValue={event.start_time} required />
          </label>
        )}
        <label>
          Ends
          <input type="date" name="end_date" defaultValue={event.end_date} required />
        </label>
        {allDay ? null : (
          <label>
            Time
            <input type="time" name="end_time" defaultValue={event.end_time} required />
          </label>
        )}
      </div>
      <div className="form-row">
        <label>
          Time zone
          <select name="timezone" defaultValue={event.timezone}>
            {zones.map((z) => (
              <option key={z} value={z}>
                {z.replaceAll("_", " ")}
              </option>
            ))}
          </select>
        </label>
        <label>
          Repeats
          <select
            name="repeat"
            value={repeat}
            onChange={(e) => setRepeat(e.target.value as RepeatPreset)}
          >
            {presets.map((p) => (
              <option key={p} value={p}>
                {p === "custom" ? `Custom: ${parsed.rule}` : REPEAT_LABELS[p]}
              </option>
            ))}
          </select>
        </label>
        {repeat === "none" || repeat === "custom" ? null : (
          <label>
            Until <span className="muted small">(optional)</span>
            <input type="date" name="repeat_until" defaultValue={parsed.until ?? ""} />
          </label>
        )}
      </div>
      <p className="muted small">
        Times are in the selected time zone. Repeats follow that zone&apos;s clock, so a 09:00
        meeting stays at 09:00 when daylight saving changes.
      </p>
      <label>
        Location
        <input name="location" defaultValue={event.location} maxLength={500} />
      </label>
      <label>
        Notes
        <textarea name="description" defaultValue={event.description} rows={3} />
      </label>
      <div className="form-row">
        <label>
          Status
          <select name="status" defaultValue={event.status}>
            {Object.entries(EVENT_STATUS_LABELS).map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label>
          Project
          <select name="project_id" defaultValue={event.project_id}>
            <option value="">No project</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      {state.error ? <p className="error">{state.error}</p> : null}
      <div className="form-actions">
        <button className="button primary" disabled={pending}>
          {pending ? "Saving…" : event.id ? "Save" : "Create event"}
        </button>
      </div>
    </form>
  );
}
