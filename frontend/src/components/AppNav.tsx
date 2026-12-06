"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Icon } from "@/components/Icon";
import { isActive, NAV_GROUPS, TAB_BAR } from "@/lib/nav";

function Count({ count }: { count: number }) {
  if (count <= 0) return null;
  return (
    <span className="nav-count" aria-label={`${count} new`}>
      {count > 99 ? "99+" : count}
    </span>
  );
}

/**
 * App navigation: a grouped sidebar on wide screens, and a bottom tab bar
 * with a "More" sheet on phones. `inboxCount` is unread items plus approvals
 * waiting, shown on the Inbox link.
 */
export function AppNav({ inboxCount = 0, timeZone }: { inboxCount?: number; timeZone: string }) {
  const pathname = usePathname();
  // The page the "More" sheet was opened on: landing anywhere else closes it.
  const [openOn, setOpenOn] = useState<string | null>(null);
  const moreOpen = openOn === pathname;
  const setMoreOpen = (open: boolean) => setOpenOn(open ? pathname : null);

  useEffect(() => {
    if (!moreOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpenOn(null);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [moreOpen]);

  const all = NAV_GROUPS.flatMap((g) => g.links);
  const tabs = TAB_BAR.map((href) => all.find((l) => l.href === href)!);
  const moreActive = !tabs.some((t) => isActive(t.href, pathname));

  const groups = (
    <>
      {NAV_GROUPS.map((group) => (
        <div className="nav-group" key={group.label}>
          <div className="nav-group-label">{group.label}</div>
          {group.links.map(({ href, label, icon }) => {
            const active = isActive(href, pathname);
            return (
              <Link
                key={href}
                href={href}
                className={`nav-item${active ? " active" : ""}`}
                aria-current={active ? "page" : undefined}
              >
                <Icon name={icon} />
                <span className="nav-label">{label}</span>
                {href === "/inbox" ? <Count count={inboxCount} /> : null}
              </Link>
            );
          })}
        </div>
      ))}
    </>
  );

  return (
    <>
      <aside className="sidebar">
        <Link href="/today" className="brand">
          <span className="brand-mark" aria-hidden="true">
            PO
          </span>
          Personal Operations
        </Link>
        <nav className="sidebar-nav" aria-label="Main">
          {groups}
        </nav>
        <div className="sidebar-foot muted small" title="Times are shown in this time zone">
          <Icon name="globe" />
          {timeZone}
        </div>
      </aside>

      <header className="mobile-top">
        <Link href="/today" className="brand">
          <span className="brand-mark" aria-hidden="true">
            PO
          </span>
          Personal Operations
        </Link>
        <span className="muted small" title="Times are shown in this time zone">
          {timeZone}
        </span>
      </header>

      <nav className="tabbar" aria-label="Main">
        {tabs.map(({ href, label, icon }) => {
          const active = isActive(href, pathname);
          return (
            <Link
              key={href}
              href={href}
              className={`tab-item${active ? " active" : ""}`}
              aria-current={active ? "page" : undefined}
            >
              <span className="tab-icon">
                <Icon name={icon} />
                {href === "/inbox" ? <Count count={inboxCount} /> : null}
              </span>
              {label}
            </Link>
          );
        })}
        <button
          type="button"
          className={`tab-item${moreActive || moreOpen ? " active" : ""}`}
          aria-expanded={moreOpen}
          aria-controls="more-sheet"
          onClick={() => setMoreOpen(!moreOpen)}
        >
          <span className="tab-icon">
            <Icon name="menu" />
          </span>
          More
        </button>
      </nav>

      {moreOpen ? (
        <div className="sheet-backdrop" onClick={() => setMoreOpen(false)}>
          <div
            id="more-sheet"
            className="sheet"
            role="dialog"
            aria-label="All sections"
            onClick={(e) => e.stopPropagation()}
          >
            {groups}
          </div>
        </div>
      ) : null}
    </>
  );
}
