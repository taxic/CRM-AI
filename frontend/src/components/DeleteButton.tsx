/** A delete form that asks for a second click, without a browser dialog. */
export function DeleteButton({
  action,
  id,
  returnTo,
  label,
  note,
}: {
  action: (form: FormData) => Promise<void>;
  id: string;
  returnTo: string;
  label: string;
  note: string;
}) {
  return (
    <details className="danger-zone">
      <summary className="button danger">{label}</summary>
      <form action={action} className="confirm">
        <input type="hidden" name="id" value={id} />
        <input type="hidden" name="return_to" value={returnTo} />
        <span className="muted small">{note}</span>
        <button className="button danger solid">Yes, delete</button>
      </form>
    </details>
  );
}
