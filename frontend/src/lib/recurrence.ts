/**
 * The simple repeat choices offered in the event form, as RFC 5545 RRULEs.
 *
 * The backend accepts any DAILY/WEEKLY/MONTHLY/YEARLY rule. A rule created
 * elsewhere that does not match a preset is shown as "custom" and kept as is.
 */

export type RepeatPreset = "none" | "daily" | "weekdays" | "weekly" | "monthly" | "yearly" | "custom";

const PRESETS: Record<Exclude<RepeatPreset, "none" | "custom">, string> = {
  daily: "FREQ=DAILY",
  weekdays: "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
  weekly: "FREQ=WEEKLY",
  monthly: "FREQ=MONTHLY",
  yearly: "FREQ=YEARLY",
};

export const REPEAT_LABELS: Record<RepeatPreset, string> = {
  none: "Does not repeat",
  daily: "Every day",
  weekdays: "Every weekday (Mon-Fri)",
  weekly: "Every week",
  monthly: "Every month",
  yearly: "Every year",
  custom: "Custom rule",
};

export interface ParsedRule {
  preset: RepeatPreset;
  /** Last day of the series ("YYYY-MM-DD"), if it has an UNTIL. */
  until: string | null;
  rule: string | null;
}

function splitUntil(rule: string): { base: string; until: string | null } {
  const parts = rule.split(";");
  const untilPart = parts.find((p) => p.startsWith("UNTIL="));
  const base = parts.filter((p) => !p.startsWith("UNTIL=")).join(";");
  if (!untilPart) return { base, until: null };
  const v = untilPart.slice("UNTIL=".length);
  return { base, until: `${v.slice(0, 4)}-${v.slice(4, 6)}-${v.slice(6, 8)}` };
}

export function parseRule(rule: string | null | undefined): ParsedRule {
  if (!rule) return { preset: "none", until: null, rule: null };
  const { base, until } = splitUntil(rule.toUpperCase());
  const preset = (Object.keys(PRESETS) as (keyof typeof PRESETS)[]).find((k) => PRESETS[k] === base);
  return preset ? { preset, until, rule } : { preset: "custom", until: null, rule };
}

/**
 * Build the rule for a preset. `until` is the last day (inclusive) in the
 * event's own time zone; `custom` returns the existing rule unchanged.
 */
export function buildRule(
  preset: RepeatPreset,
  until: string | null,
  existing: string | null = null,
): string | null {
  if (preset === "none") return null;
  if (preset === "custom") return existing;
  const base = PRESETS[preset];
  if (!until) return base;
  return `${base};UNTIL=${until.replaceAll("-", "")}T235959`;
}

export function describeRule(rule: string | null | undefined): string | null {
  const parsed = parseRule(rule);
  if (parsed.preset === "none") return null;
  if (parsed.preset === "custom") return `Repeats: ${parsed.rule}`;
  const label = REPEAT_LABELS[parsed.preset];
  return parsed.until ? `${label}, until ${parsed.until}` : label;
}
