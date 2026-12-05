"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/today", label: "Today" },
  { href: "/inbox", label: "Inbox" },
  { href: "/tasks", label: "Tasks" },
  { href: "/calendar", label: "Calendar" },
  { href: "/people", label: "People" },
  { href: "/assistant", label: "Assistant" },
  { href: "/memory", label: "Memory" },
  { href: "/automations", label: "Automations" },
  { href: "/integrations", label: "Integrations" },
  { href: "/", label: "System status" },
];

/** `inboxCount`: unread items plus approvals waiting, shown on the Inbox link. */
export function NavLinks({ inboxCount = 0 }: { inboxCount?: number }) {
  const pathname = usePathname();
  return (
    <nav className="nav">
      {LINKS.map(({ href, label }) => {
        const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
        return (
          <Link
            key={href}
            href={href}
            className={`nav-item${active ? " active" : ""}`}
            aria-current={active ? "page" : undefined}
          >
            {label}
            {href === "/inbox" && inboxCount > 0 ? (
              <span className="nav-count" aria-label={`${inboxCount} new`}>
                {inboxCount > 99 ? "99+" : inboxCount}
              </span>
            ) : null}
          </Link>
        );
      })}
    </nav>
  );
}
