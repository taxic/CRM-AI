import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Personal Operations",
  description: "Self-hosted personal operations system",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <header className="topbar">
          <span className="brand">Personal Operations</span>
          <nav>
            <span className="nav-item active">System status</span>
          </nav>
        </header>
        <main className="container">{children}</main>
      </body>
    </html>
  );
}
