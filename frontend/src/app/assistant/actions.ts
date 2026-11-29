"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { deleteConversation, sendChat, testCapabilities } from "@/lib/assistant";
import { formFields } from "@/lib/forms";
import { viewerTimeZone } from "@/lib/timezone";

export interface ChatState {
  error: string | null;
  /** The unsent message, so a failed send does not lose what was typed. */
  draft: string;
  attempt: number;
}

export async function sendMessage(prev: ChatState, form: FormData): Promise<ChatState> {
  const { message, conversation_id } = formFields(form);
  const text = (message ?? "").trim();
  if (!text) return { error: "Type a message first.", draft: "", attempt: prev.attempt + 1 };
  const res = await sendChat({
    message: text,
    conversation_id: conversation_id || undefined,
    timezone: await viewerTimeZone(),
  });
  if (!res.ok) return { error: res.error, draft: text, attempt: prev.attempt + 1 };
  // The assistant may have changed tasks: refresh every page.
  revalidatePath("/", "layout");
  redirect(`/assistant?c=${encodeURIComponent(res.data.conversation_id)}`);
}

export async function runCapabilityTest(form: FormData): Promise<void> {
  const { conversation_id } = formFields(form);
  await testCapabilities();
  revalidatePath("/assistant");
  redirect(conversation_id ? `/assistant?c=${encodeURIComponent(conversation_id)}` : "/assistant");
}

export async function removeConversation(form: FormData): Promise<void> {
  const { id } = formFields(form);
  if (id) await deleteConversation(id);
  revalidatePath("/assistant");
  redirect("/assistant");
}
