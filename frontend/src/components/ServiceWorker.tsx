"use client";

import { useEffect } from "react";

/**
 * Registers public/sw.js, which shows a "can't reach home" page when the
 * server is out of reach. Browsers only allow this over HTTPS or on localhost;
 * elsewhere the app works as before, without it.
 */
export function ServiceWorker() {
  useEffect(() => {
    if (process.env.NODE_ENV !== "production" || !("serviceWorker" in navigator)) return;
    navigator.serviceWorker
      .register("/sw.js", { updateViaCache: "none" })
      .catch((err) => console.warn("Service worker not registered:", err));
  }, []);
  return null;
}
