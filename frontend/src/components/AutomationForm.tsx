"use client";

import { useActionState, useState } from "react";
import { saveAutomation, type FormState } from "@/app/automations/actions";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export interface AutomationValues {
  id?: string;
  name: string;
  enabled: boolean;
  schedule: "daily" | "interval";
  time_of_day: string;
  weekdays: number[];
  interval_minutes: number;
  timezone: string;
  action: "notify" | "assistant" | "briefing";
  message: string;
}

const initial: FormState = { error: null, saved: 0 };

export function AutomationForm({
  values,
  timeZones,
  assistantReady,
}: {
  values: AutomationValues;
  timeZones: string[];
  /** False when no chat model is configured: assistant runs would fail. */
  assistantReady: boolean;
}) {
  const [state, action, pending] = useActionState(saveAutomation, initial);
  const [schedule, setSchedule] = useState(values.schedule);
  const [kind, setKind] = useState(values.action);
  const editing = Boolean(values.id);
  return (
    <form key={state.saved} action={action} className="form" aria-label={editing ? "Edit automation" : "New automation"}>
      {values.id ? <input type="hidden" name="id" value={values.id} /> : null}
      <div className="form-row">
        <label>
          Name
          <input name="name" defaultValue={values.name} required maxLength={200} placeholder="Morning review" />
        </label>
        <label>
          What it does
          <select name="action" value={kind} onChange={(e) => setKind(e.target.value as AutomationValues["action"])}>
            <option value="assistant">Ask the assistant, send me the answer</option>
            <option value="notify">Send me a fixed reminder</option>
            <option value="briefing">Send me the daily briefing</option>
          </select>
        </label>
      </div>
      {kind === "briefing" ? (
        <>
          <input type="hidden" name="message" value="Daily briefing" />
          <p className="small muted">
            Builds the Today page (meetings, what to do first, promises due, people to get back to) and posts it to your
            inbox{assistantReady ? ", with a short summary written by your chat model" : ""}.
          </p>
        </>
      ) : (
      <label>
        {kind === "assistant" ? "Prompt for the assistant" : "Message"}
        <textarea
          name="message"
          defaultValue={values.message}
          required
          rows={3}
          maxLength={10000}
          placeholder={
            kind === "assistant"
              ? "List what is overdue and what is due today, most important first."
              : "Fill in the timesheet."
          }
        />
      </label>
      )}
      {kind === "assistant" ? (
        <p className="small muted">
          The assistant runs on its own and the answer lands in your inbox. Any change it wants to make (a task, a
          reminder, a memory) waits there for your approval.
          {assistantReady ? "" : " No chat model is configured yet, so these runs will fail until MODEL_CHAT is set."}
        </p>
      ) : null}
      <div className="form-row">
        <label>
          Repeat
          <select
            name="schedule"
            value={schedule}
            onChange={(e) => setSchedule(e.target.value as AutomationValues["schedule"])}
          >
            <option value="daily">At a time of day</option>
            <option value="interval">Every few minutes or hours</option>
          </select>
        </label>
        {schedule === "daily" ? (
          <label>
            Time
            <input type="time" name="time_of_day" defaultValue={values.time_of_day} required />
          </label>
        ) : (
          <label>
            Every (minutes)
            <input type="number" name="interval_minutes" min={5} step={5} defaultValue={values.interval_minutes} required />
          </label>
        )}
        <label>
          Time zone
          <select name="timezone" defaultValue={values.timezone}>
            {timeZones.map((z) => (
              <option key={z} value={z}>
                {z}
              </option>
            ))}
          </select>
        </label>
      </div>
      {schedule === "daily" ? (
        <fieldset className="weekdays">
          <legend className="small">On</legend>
          {WEEKDAYS.map((d, i) => (
            <label key={d} className="checkbox">
              <input type="checkbox" name={`wd${i}`} defaultChecked={values.weekdays.includes(i)} /> {d}
            </label>
          ))}
        </fieldset>
      ) : null}
      <label className="checkbox">
        <input type="checkbox" name="enabled" defaultChecked={values.enabled} /> Active (runs on its schedule)
      </label>
      <div className="form-actions">
        <button className="button primary" disabled={pending}>
          {pending ? "Saving…" : editing ? "Save" : "Add automation"}
        </button>
      </div>
      {state.error ? <p className="error form-error">{state.error}</p> : null}
    </form>
  );
}
