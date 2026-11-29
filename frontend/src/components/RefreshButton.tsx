"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";

export function RefreshButton() {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  return (
    <button
      className="button"
      onClick={() => startTransition(() => router.refresh())}
      disabled={pending}
    >
      {pending ? "Checking…" : "Re-check"}
    </button>
  );
}
