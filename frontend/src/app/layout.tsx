import type { Metadata } from "next";
import { NavLinks } from "@/components/NavLinks";
import { TimeZoneSync } from "@/components/TimeZoneSync";
import { viewerTimeZone } from "@/lib/timezone";
import "./globals.css";

export const metadata: Metadata = {
  title: "Personal Operations",
  description: "Self-hosted personal operations system",
};

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const tz = await viewerTimeZone();
  return (
    <html lang="en">
      <body>
        <header className="topbar">
          <span className="brand">Personal Operations</span>
          <NavLinks />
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
