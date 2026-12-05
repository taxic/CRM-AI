"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { request } from "@/lib/backend";
import { formFields, safeReturnPath } from "@/lib/forms";
import { refreshBriefing, type Suggestion } from "@/lib/intelligence";
import { viewerTimeZone } from "@/lib/timezone";

function back(fields: Record<string, string | undefined>, error?: string): never {
  const path = safeReturnPath(fields.return_to, "/today");
  redirect(error ? `${path}${path.includes("?") ? "&" : "?"}error=${encodeURIComponent(error)}` : path);
}

/** Accept, dismiss or snooze (until tomorrow morning) a suggested follow-up. */
export async function decideSuggestion(form: FormData): Promise<void> {
  const fields = formFields(form);
  const { id, op } = fields;
  if (!id || !op) return;
  const path = `/api/suggestions/${encodeURIComponent(id)}`;
  let res;
  if (op === "accept") {
    res = await request<Suggestion>(`${path}/accept`, {
      method: "POST",
      body: { timezone: await viewerTimeZone() },
    });
  } else if (op === "dismiss") {
    res = await request<Suggestion>(`${path}/dismiss`, { method: "POST" });
  } else if (op === "snooze" && fields.until) {
    res = await request<Suggestion>(`${path}/snooze`, { method: "POST", body: { until: fields.until } });
  } else {
    return;
  }
  revalidatePath("/", "layout");
  back(fields, res.ok ? undefined : res.error);
}

/** Rebuild today's briefing, with the model's summary. */
export async function rebuildBriefing(): Promise<void> {
  const res = await refreshBriefing(await viewerTimeZone());
  revalidatePath("/today");
  if (!res.ok) redirect(`/today?error=${encodeURIComponent(res.error)}`);
}

/** Look for follow-ups now instead of waiting for the worker. */
export async function checkFollowUps(form: FormData): Promise<void> {
  const fields = formFields(form);
  const res = await request<{ summary: string | null }>("/api/suggestions/detect", {
    method: "POST",
    timeoutMs: 180_000,
  });
  revalidatePath("/", "layout");
  back(fields, res.ok ? undefined : res.error);
}

/** Create a weekday-morning briefing automation in the viewer's time zone. */
export async function scheduleBriefing(form: FormData): Promise<void> {
  const { time } = formFields(form);
  const res = await request("/api/automations", {
    method: "POST",
    body: {
      name: "Morning briefing",
      schedule: "daily",
      time_of_day: time && /^\d{2}:\d{2}$/.test(time) ? time : "07:30",
      weekdays: [0, 1, 2, 3, 4],
      timezone: await viewerTimeZone(),
      action: "briefing",
      message: "Daily briefing",
    },
  });
  revalidatePath("/", "layout");
  if (!res.ok) redirect(`/today?error=${encodeURIComponent(res.error)}`);
}
