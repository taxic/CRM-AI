import type { Metadata } from "next";
import { Suspense } from "react";
import { AppNav } from "@/components/AppNav";
import { NavProgress } from "@/components/NavProgress";
import { TimeZoneSync } from "@/components/TimeZoneSync";
import { inboxCount } from "@/lib/automation";
import { viewerTimeZone } from "@/lib/timezone";
import "./globals.css";

export const metadata: Metadata = {
  title: "Personal Operations",
  description: "Self-hosted personal operations system",
};

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const [tz, count] = await Promise.all([viewerTimeZone(), inboxCount()]);
  const newItems = count.ok ? count.data.unread + count.data.pending_approvals : 0;
  return (
    <html lang="en">
      <body>
        <Suspense fallback={null}>
          <NavProgress />
        </Suspense>
        <div className="shell">
          <AppNav inboxCount={newItems} timeZone={tz} />
          <main className="container">{children}</main>
        </div>
        <TimeZoneSync current={tz} />
      </body>
    </html>
  );
}
