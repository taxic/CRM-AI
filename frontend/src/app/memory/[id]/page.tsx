import Link from "next/link";
import { BackLink } from "@/components/BackLink";
import { DeleteButton } from "@/components/DeleteButton";
import { EditMemoryForm } from "@/components/MemoryForms";
import { safeReturnPath } from "@/lib/forms";
import { getMemory, getSource, sourceHref } from "@/lib/memory";
import { formatInstant } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";
import { deleteMemory } from "../actions";

export const dynamic = "force-dynamic";

export default async function MemoryDetailPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ return_to?: string }>;
}) {
  const { id } = await params;
  const returnTo = safeReturnPath((await searchParams).return_to, "/memory");
  const tz = await viewerTimeZone();
  const res = await getMemory(id);
  if (!res.ok) {
    return (
      <section className="card">
        <p className="error">{res.status === 404 ? "This memory no longer exists." : res.error}</p>
        <Link href={returnTo}>Back</Link>
      </section>
    );
  }
  const memory = res.data;
  const sourceRes = memory.source_id ? await getSource(memory.source_id) : null;
  const source = sourceRes?.ok ? sourceRes.data : null;
  const when = (iso: string) => formatInstant(iso, tz, { dateStyle: "medium", timeStyle: "short" });

  return (
    <>
      <div className="page-head">
        <div>
          <BackLink href={returnTo} />
          <h1>Edit memory</h1>
          <p className="muted small">
            {memory.origin === "assistant" ? "Saved by the assistant" : "Added by you"} {when(memory.created_at)}
            {memory.last_recalled_at ? ` · last used by the assistant ${when(memory.last_recalled_at)}` : ""}
          </p>
        </div>
      </div>
      <section className="card">
        <EditMemoryForm
          memory={{ id: memory.id, content: memory.content, kind: memory.kind, status: memory.status }}
          returnTo={returnTo}
        />
      </section>
      <section className="card" aria-label="Where this came from">
        <h2>Where this came from</h2>
        {source ? (
          <>
            <p className="small muted">
              {source.title ?? source.kind} · {when(source.captured_at)}
              {sourceHref(source) ? (
                <>
                  {" · "}
                  <Link href={sourceHref(source)!}>Open</Link>
                </>
              ) : null}
            </p>
            {source.excerpt ? <blockquote className="excerpt">{source.excerpt}</blockquote> : null}
          </>
        ) : (
          <p className="small muted">
            {memory.origin === "user" ? "You added this yourself." : "No source was recorded."}
          </p>
        )}
      </section>
      <DeleteButton
        action={deleteMemory}
        id={memory.id}
        returnTo={returnTo}
        label="Delete memory"
        note="Deleting is permanent (Forget keeps it, unused). The deletion is recorded in the activity log."
      />
    </>
  );
}
