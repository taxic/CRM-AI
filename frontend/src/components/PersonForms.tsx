"use client";

import { useActionState } from "react";
import { createPerson, updatePerson, type FormState } from "@/app/people/actions";
import type { Person } from "@/lib/intelligence";

const initial: FormState = { error: null, saved: 0 };

export function AddPersonForm() {
  const [state, action, pending] = useActionState(createPerson, initial);
  return (
    <form key={state.saved} action={action} className="quick-add" aria-label="Add a person">
      <input name="name" placeholder="Name" required maxLength={200} aria-label="Name" />
      <input name="email" type="email" placeholder="Email (matches their mail)" aria-label="Email" />
      <input
        name="contact_every_days"
        type="number"
        min={1}
        max={3650}
        placeholder="Every … days"
        title="Keep in touch every how many days (optional)"
        aria-label="Keep in touch every how many days"
      />
      <button className="button primary" disabled={pending}>
        {pending ? "Adding…" : "Add person"}
      </button>
      {state.error ? <p className="error form-error">{state.error}</p> : null}
    </form>
  );
}

export function EditPersonForm({ person }: { person: Person }) {
  const [state, action, pending] = useActionState(updatePerson, initial);
  return (
    <form action={action} className="form" aria-label="Edit person">
      <input type="hidden" name="id" value={person.id} />
      <div className="form-row">
        <label>
          Name
          <input name="name" defaultValue={person.name} required maxLength={200} />
        </label>
        <label>
          Email
          <input name="email" type="email" defaultValue={person.email ?? ""} />
        </label>
        <label>
          Phone
          <input name="phone" defaultValue={person.phone ?? ""} maxLength={50} />
        </label>
      </div>
      <div className="form-row">
        <label>
          Organisation
          <input name="organization" defaultValue={person.organization ?? ""} maxLength={200} />
        </label>
        <label>
          Role
          <input name="job_title" defaultValue={person.job_title ?? ""} maxLength={200} />
        </label>
        <label>
          Keep in touch every (days)
          <input
            name="contact_every_days"
            type="number"
            min={1}
            max={3650}
            defaultValue={person.contact_every_days ?? ""}
            placeholder="Leave empty to use your usual rhythm"
          />
        </label>
      </div>
      <label>
        Notes
        <textarea name="notes" rows={3} defaultValue={person.notes ?? ""} maxLength={20000} />
      </label>
      <div className="form-actions">
        <button className="button primary" disabled={pending}>
          {pending ? "Saving…" : "Save"}
        </button>
        {state.saved && !state.error ? <span className="muted small">Saved</span> : null}
        {state.error ? <p className="error form-error">{state.error}</p> : null}
      </div>
    </form>
  );
}
