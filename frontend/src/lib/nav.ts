import type { IconName } from "@/components/Icon";

export type NavLink = { href: string; label: string; icon: IconName };

export const NAV_GROUPS: { label: string; links: NavLink[] }[] = [
  {
    label: "Daily",
    links: [
      { href: "/today", label: "Today", icon: "sun" },
      { href: "/inbox", label: "Inbox", icon: "inbox" },
      { href: "/tasks", label: "Tasks", icon: "check" },
      { href: "/calendar", label: "Calendar", icon: "calendar" },
      { href: "/fitness", label: "Health", icon: "heart" },
    ],
  },
  {
    label: "People & notes",
    links: [
      { href: "/people", label: "People", icon: "people" },
      { href: "/memory", label: "Memory", icon: "book" },
    ],
  },
  {
    label: "Assistant",
    links: [
      { href: "/assistant", label: "Assistant", icon: "chat" },
      { href: "/automations", label: "Automations", icon: "bolt" },
    ],
  },
  {
    label: "System",
    links: [
      { href: "/integrations", label: "Integrations", icon: "plug" },
      { href: "/", label: "System status", icon: "pulse" },
    ],
  },
];

/** Shown in the phone tab bar; everything else lives behind "More". */
export const TAB_BAR = ["/today", "/inbox", "/tasks", "/calendar"];

export function isActive(href: string, pathname: string): boolean {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

/**
 * Text for a back link to an in-app path: the section name when it points at
 * a section's main page ("/tasks?view=done" -> "Tasks"), otherwise "Back".
 */
export function backLabel(path: string): string {
  const pathname = path.split(/[?#]/)[0] || "/";
  for (const group of NAV_GROUPS) {
    for (const link of group.links) {
      if (link.href === pathname) return link.label;
    }
  }
  return "Back";
}
