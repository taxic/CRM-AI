"use client";

import { useActionState, useState } from "react";
import { sendMessage, type ChatState } from "@/app/assistant/actions";

const initial: ChatState = { error: null, draft: "", attempt: 0 };

export function ChatForm({ conversationId, disabled }: { conversationId: string | null; disabled?: boolean }) {
  const [state, action, pending] = useActionState(sendMessage, initial);
  const [sending, setSending] = useState("");

  return (
    <>
      {pending && sending ? (
        <div className="chat-pending" aria-live="polite">
          <div className="bubble bubble-user">{sending}</div>
          <p className="muted small">Thinking… local models can take a while, especially on CPU.</p>
        </div>
      ) : null}
      <form
        action={action}
        className="chat-form"
        aria-label="Message the assistant"
        onSubmit={(e) => setSending(String(new FormData(e.currentTarget).get("message") ?? ""))}
      >
        {conversationId ? <input type="hidden" name="conversation_id" value={conversationId} /> : null}
        <textarea
          key={state.attempt}
          name="message"
          defaultValue={state.draft}
          placeholder="Ask about your tasks and calendar, or say what needs doing…"
          aria-label="Message"
          rows={2}
          maxLength={4000}
          required
          disabled={disabled}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
        />
        <button className="button primary" disabled={pending || disabled}>
          {pending ? "Sending…" : "Send"}
        </button>
        {state.error ? <p className="error form-error">{state.error}</p> : null}
      </form>
    </>
  );
}
