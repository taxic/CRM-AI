"use client";

import { useActionState } from "react";
import { createMemory, updateMemory, type FormState } from "@/app/memory/actions";
import { KIND_HELP, KIND_LABELS, type MemoryKind, type MemoryStatus } from "@/lib/memory";

const initial: FormState = { error: null, saved: 0 };

function KindSelect({ defaultValue }: { defaultValue: MemoryKind }) {
  return (
    <select name="kind" defaultValue={defaultValue} aria-label="Kind">
      {(Object.keys(KIND_LABELS) as MemoryKind[]).map((k) => (
        <option key={k} value={k} title={KIND_HELP[k]}>
          {KIND_LABELS[k]}
        </option>
      ))}
    </select>
  );
}

export function AddMemoryForm() {
  const [state, action, pending] = useActionState(createMemory, initial);
  return (
    // Remounting after each save clears the inputs.
    <form key={state.saved} action={action} className="quick-add" aria-label="Add a memory">
      <input
        name="content"
        placeholder="Something to remember, e.g. “Ana prefers calls to emails”"
        required
        maxLength={2000}
        aria-label="Memory"
      />
      <KindSelect defaultValue="fact" />
      <button className="button primary" disabled={pending}>
        {pending ? "Saving…" : "Remember"}
      </button>
      {state.error ? <p className="error form-error">{state.error}</p> : null}
    </form>
  );
}

export function EditMemoryForm({
  memory,
  returnTo,
}: {
  memory: { id: string; content: string; kind: MemoryKind; status: MemoryStatus };
  returnTo: string;
}) {
  const [state, action, pending] = useActionState(updateMemory, initial);
  return (
    <form action={action} className="form">
      <input type="hidden" name="id" value={memory.id} />
      <input type="hidden" name="return_to" value={returnTo} />
      <label>
        Memory
        <textarea name="content" defaultValue={memory.content} required maxLength={2000} rows={3} />
      </label>
      <div className="form-row">
        <label>
          Kind
          <KindSelect defaultValue={memory.kind} />
        </label>
        <label>
          Status
          <select name="status" defaultValue={memory.status}>
            <option value="active">Active (the assistant uses it)</option>
            <option value="archived">Forgotten (kept, but not used)</option>
          </select>
        </label>
      </div>
      <div className="form-actions">
        <button className="button primary" disabled={pending}>
          {pending ? "Saving…" : "Save"}
        </button>
      </div>
      {state.error ? <p className="error form-error">{state.error}</p> : null}
    </form>
  );
}
