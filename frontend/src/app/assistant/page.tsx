import Link from "next/link";
import { ChatForm } from "@/components/ChatForm";
import {
  actionHref,
  chatEntries,
  getAssistantStatus,
  getConversation,
  listConversations,
  MODE_HELP,
  MODE_LABELS,
  type AssistantStatus,
  type RecalledItem,
} from "@/lib/assistant";
import { recordHref } from "@/lib/memory";
import { removeConversation, runCapabilityTest } from "./actions";

export const dynamic = "force-dynamic";

const EXAMPLES = [
  "What's overdue?",
  "What's on my calendar this week?",
  "Remind me to send the invoice to Acme by Friday 5pm, high priority",
  "I've finished the quarterly report",
  "Matt prefers meetings before noon",
];

export default async function AssistantPage({ searchParams }: { searchParams: Promise<{ c?: string }> }) {
  const { c } = await searchParams;
  const [statusRes, listRes, convRes] = await Promise.all([
    getAssistantStatus(),
    listConversations(),
    c ? getConversation(c) : Promise.resolve(null),
  ]);
  const status = statusRes.ok ? statusRes.data : null;
  const conversations = listRes.ok ? listRes.data.items : [];
  const conversation = convRes?.ok ? convRes.data : null;
  const entries = conversation ? chatEntries(conversation.messages) : [];

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Assistant</h1>
          <p className="muted">Runs on your local model. Changes it makes and memories it saves are recorded in the activity log.</p>
        </div>
      </div>

      <div className="assistant-layout">
        <aside className="card conversations" aria-label="Conversations">
          <div className="card-head">
            <h2>Chats</h2>
            <Link href="/assistant" className="button">
              New
            </Link>
          </div>
          {conversations.length ? (
            <ul>
              {conversations.map((conv) => (
                <li key={conv.id}>
                  <Link
                    href={`/assistant?c=${conv.id}`}
                    className={conv.id === conversation?.id ? "active" : undefined}
                    aria-current={conv.id === conversation?.id ? "page" : undefined}
                  >
                    {conv.title}
                  </Link>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted small">No chats yet.</p>
          )}
        </aside>

        <section className="card chat">
          {statusRes.ok ? (
            <ModelBanner status={status!} conversationId={conversation?.id ?? null} />
          ) : (
            <p className="error">{statusRes.error}</p>
          )}
          {convRes && !convRes.ok ? <p className="error">{convRes.error}</p> : null}

          <div className="chat-log">
            {entries.length === 0 ? (
              <div className="chat-empty">
                <p className="muted">Try asking:</p>
                <ul>
                  {EXAMPLES.map((e) => (
                    <li key={e}>“{e}”</li>
                  ))}
                </ul>
              </div>
            ) : (
              entries.map((entry, index) => (
                <div key={entry.id} className={`bubble bubble-${entry.role}`}>
                  {entry.actions.length ? (
                    <ul className="actions" aria-label="Actions taken">
                      {entry.actions.map((a, i) => {
                        const href = actionHref(a);
                        return (
                          <li key={i} className={a.ok ? "action" : "action action-failed"}>
                            <span aria-hidden="true">{a.approval_id ? "⏳" : a.ok ? "✓" : "✕"}</span>{" "}
                            {href ? <Link href={href}>{a.summary}</Link> : a.summary}
                          </li>
                        );
                      })}
                    </ul>
                  ) : null}
                  <div className="bubble-text">{entry.text}</div>
                  {index === entries.length - 1 && entry.actions.some((a) => a.approval_id) ? (
                    <p className="muted small">
                      Waiting for your approval in the <Link href="/inbox">Inbox</Link>. Once you decide, the assistant
                      picks up from here.
                    </p>
                  ) : null}
                  {entry.recalled.length ? <Recalled items={entry.recalled} /> : null}
                </div>
              ))
            )}
          </div>

          <ChatForm conversationId={conversation?.id ?? null} disabled={!status?.model} />
          {conversation ? (
            <form action={removeConversation} className="chat-delete">
              <input type="hidden" name="id" value={conversation.id} />
              <button className="button small">Delete this chat</button>
              <span className="muted small"> Tasks and memories it created or changed are kept.</span>
            </form>
          ) : null}
        </section>
      </div>
    </>
  );
}

function Recalled({ items }: { items: RecalledItem[] }) {
  return (
    <details className="recalled">
      <summary>Used {items.length} remembered item{items.length === 1 ? "" : "s"}</summary>
      <ul>
        {items.map((item) => {
          const href = recordHref(item.entity_type, item.id);
          return (
            <li key={`${item.entity_type}:${item.id}`}>
              {item.entity_type}: {href ? <Link href={href}>{item.title}</Link> : item.title}
            </li>
          );
        })}
      </ul>
    </details>
  );
}

function ModelBanner({ status, conversationId }: { status: AssistantStatus; conversationId: string | null }) {
  if (!status.model) {
    return (
      <div className="model-banner warn">
        <strong>No chat model configured.</strong> Install one with <code>ollama pull qwen3:8b</code>, set{" "}
        <code>MODEL_CHAT=qwen3:8b</code> in <code>.env</code> and restart the backend. See the README.
      </div>
    );
  }
  const report = status.capabilities;
  return (
    <div className={`model-banner${status.mode === "chat_only" ? " warn" : ""}`}>
      <div>
        <strong>{status.model}</strong>
        {status.mode ? (
          <>
            {" · "}
            <span className="badge badge-muted">{MODE_LABELS[status.mode]}</span>
            {status.mode_setting !== "auto" ? <span className="muted small"> (set by ASSISTANT_MODE)</span> : null}
            {!status.allow_writes ? <span className="muted small"> · read-only</span> : null}
            {status.allow_writes && !status.auto_memory ? (
              <span className="muted small"> · remembers only when asked</span>
            ) : null}
            <p className="small muted">{MODE_HELP[status.mode]}</p>
          </>
        ) : (
          <p className="small muted">Capabilities are tested automatically before the first message.</p>
        )}
        {report ? (
          <p className="small muted">
            Tool calling: {report.tool_calling.passed ? "passed" : "failed"} ({report.tool_calling.detail}).
            Structured output: {report.structured_output.passed ? "passed" : "failed"} (
            {report.structured_output.detail}).
          </p>
        ) : null}
      </div>
      <form action={runCapabilityTest}>
        {conversationId ? <input type="hidden" name="conversation_id" value={conversationId} /> : null}
        <button className="button small">{report ? "Re-test model" : "Test model"}</button>
      </form>
    </div>
  );
}
