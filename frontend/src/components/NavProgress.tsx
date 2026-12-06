"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

/**
 * A thin bar along the top of the window that starts the moment an in-app
 * link is clicked and finishes when the new page arrives, so every click
 * gets immediate feedback even while the server is still rendering.
 */
export function NavProgress() {
  const pathname = usePathname();
  const search = useSearchParams().toString();
  const route = `${pathname}?${search}`;
  const routeRef = useRef(route);
  // The route a navigation started from; once the route differs, it landed.
  const [startedOn, setStartedOn] = useState<string | null>(null);
  const state = startedOn === null ? "idle" : startedOn === route ? "loading" : "done";

  useEffect(() => {
    routeRef.current = route;
  }, [route]);

  useEffect(() => {
    let stuck: ReturnType<typeof setTimeout> | undefined;
    const onClick = (e: MouseEvent) => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const a = (e.target as Element | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
      if (!a || a.target === "_blank" || a.hasAttribute("download")) return;
      const url = new URL(a.href, location.href);
      if (url.origin !== location.origin) return;
      if (url.pathname === location.pathname && url.search === location.search) return;
      setStartedOn(routeRef.current);
      // Never leave the bar stuck if a navigation is abandoned.
      clearTimeout(stuck);
      stuck = setTimeout(() => setStartedOn(null), 15000);
    };
    document.addEventListener("click", onClick);
    return () => {
      document.removeEventListener("click", onClick);
      clearTimeout(stuck);
    };
  }, []);

  useEffect(() => {
    if (state !== "done") return;
    const t = setTimeout(() => setStartedOn(null), 400);
    return () => clearTimeout(t);
  }, [state]);

  return <div className={`nav-progress ${state}`} aria-hidden="true" />;
}
