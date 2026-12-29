import type { Metadata, Viewport } from "next";
import { Suspense } from "react";
import { AppNav } from "@/components/AppNav";
import { NavProgress } from "@/components/NavProgress";
import { ServiceWorker } from "@/components/ServiceWorker";
import { TimeZoneSync } from "@/components/TimeZoneSync";
import { inboxCount } from "@/lib/automation";
import { viewerTimeZone } from "@/lib/timezone";
import "./globals.css";

export const metadata: Metadata = {
  title: "Personal Operations",
  description: "Self-hosted personal operations system",
  appleWebApp: { title: "Personal Ops" },
};

// Colours the phone's status bar to match the header (--surface in globals.css).
export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#ffffff" },
    { media: "(prefers-color-scheme: dark)", color: "#1a1e24" },
  ],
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
        <ServiceWorker />
      </body>
    </html>
  );
}
