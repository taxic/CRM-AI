/**
 * Where Google sends the browser after sign-in (GOOGLE_REDIRECT_URI). Passes
 * the code to the backend, which exchanges it for tokens, then shows the
 * connection. The browser never sees the tokens.
 */

import { NextResponse, type NextRequest } from "next/server";
import { request } from "@/lib/backend";
import type { Integration } from "@/lib/integrations";

export const dynamic = "force-dynamic";

export async function GET(req: NextRequest) {
  const params = req.nextUrl.searchParams;
  const target = new URL("/integrations", req.nextUrl);
  const error = params.get("error");
  if (error) {
    target.searchParams.set(
      "error",
      error === "access_denied" ? "Google sign-in was cancelled." : `Google sign-in failed: ${error}`,
    );
    return NextResponse.redirect(target, 303);
  }
  const res = await request<Integration>("/api/integrations/google/callback", {
    method: "POST",
    body: { code: params.get("code"), state: params.get("state") },
    timeoutMs: 60_000,
  });
  if (!res.ok) {
    target.searchParams.set("error", res.error);
    return NextResponse.redirect(target, 303);
  }
  const done = new URL(`/integrations/${encodeURIComponent(res.data.id)}`, req.nextUrl);
  done.searchParams.set("connected", "1");
  return NextResponse.redirect(done, 303);
}
