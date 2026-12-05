import Link from "next/link";
import { decideSuggestion } from "@/app/today/actions";
import { snoozeOptions } from "@/lib/automation";
import { acceptLabel, SUGGESTION_LABELS, type Suggestion } from "@/lib/intelligence";

/** Suggested follow-ups with Accept / Snooze / Dismiss. Nothing happens until accepted. */
export function SuggestionList({
  items,
  tz,
  now,
  returnTo,
}: {
  items: Suggestion[];
  tz: string;
  now: Date;
  returnTo: string;
}) {
  const tomorrow = snoozeOptions(now, tz)[2];
  return (
    <ul className="inbox-list">
      {items.map((s) => (
        <li key={s.id} className="inbox-row" data-testid="suggestion">
          <span className={`badge badge-sugg-${s.kind}`}>{SUGGESTION_LABELS[s.kind]}</span>
          <div className="inbox-main">
            <span className="inbox-title">{s.title}</span>
            {s.reason ? <div className="task-meta">{s.reason}</div> : null}
            {s.person_id && s.kind !== "new_person" ? (
              <div className="task-meta">
                <Link href={`/people/${s.person_id}`}>Open person</Link>
              </div>
            ) : null}
          </div>
          <div className="row-actions">
            <form action={decideSuggestion}>
              <input type="hidden" name="id" value={s.id} />
              <input type="hidden" name="op" value="accept" />
              <input type="hidden" name="return_to" value={returnTo} />
              <button className="button small primary">{acceptLabel(s)}</button>
            </form>
            <form action={decideSuggestion}>
              <input type="hidden" name="id" value={s.id} />
              <input type="hidden" name="op" value="snooze" />
              <input type="hidden" name="until" value={tomorrow.until} />
              <input type="hidden" name="return_to" value={returnTo} />
              <button className="button small" title="Hide until tomorrow 08:00">
                Later
              </button>
            </form>
            <form action={decideSuggestion}>
              <input type="hidden" name="id" value={s.id} />
              <input type="hidden" name="op" value="dismiss" />
              <input type="hidden" name="return_to" value={returnTo} />
              <button className="button small">Dismiss</button>
            </form>
          </div>
        </li>
      ))}
    </ul>
  );
}
