import type { Metadata } from "next";
import { NavLinks } from "@/components/NavLinks";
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
        <header className="topbar">
          <span className="brand">Personal Operations</span>
          <NavLinks inboxCount={newItems} />
          <span className="muted small topbar-tz" title="Times are shown in this time zone">
            {tz}
          </span>
        </header>
        <TimeZoneSync current={tz} />
        <main className="container">{children}</main>
      </body>
    </html>
  );
}
