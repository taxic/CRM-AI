"use client";

import { useActionState } from "react";
import { addReminder, type FormState } from "@/app/reminders/actions";

const initial: FormState = { error: null, saved: 0 };

export function AddReminderForm({
  entityType,
  entityId,
  timezone,
}: {
  entityType: string;
  entityId: string;
  timezone: string;
}) {
  const [state, action, pending] = useActionState(addReminder, initial);
  return (
    <form key={state.saved} action={action} className="quick-add" aria-label="Add a reminder">
      <input type="hidden" name="entity_type" value={entityType} />
      <input type="hidden" name="entity_id" value={entityId} />
      <input type="hidden" name="timezone" value={timezone} />
      <input type="date" name="date" required aria-label="Reminder date" />
      <input type="time" name="time" required aria-label="Reminder time" defaultValue="09:00" />
      <input name="note" placeholder="Note (optional)" maxLength={2000} aria-label="Reminder note" />
      <button className="button" disabled={pending}>
        {pending ? "Adding…" : "Add reminder"}
      </button>
      {state.error ? <p className="error form-error">{state.error}</p> : null}
    </form>
  );
}
