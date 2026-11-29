import { cookies } from "next/headers";
import { isValidTimeZone } from "./time";

export const TZ_COOKIE = "tz";

/**
 * The viewer's time zone: detected in the browser and stored in a cookie by
 * <TimeZoneSync>, falling back to DEFAULT_TIMEZONE, then UTC.
 */
export async function viewerTimeZone(): Promise<string> {
  const fromCookie = (await cookies()).get(TZ_COOKIE)?.value;
  if (isValidTimeZone(fromCookie)) return fromCookie;
  const fallback = process.env.DEFAULT_TIMEZONE;
  return isValidTimeZone(fallback) ? fallback : "UTC";
}
