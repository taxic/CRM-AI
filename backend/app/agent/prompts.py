"""System prompts for each agent mode. Kept short: small local models follow
short, concrete instructions far better than long ones."""

import json

from app.llm.base import ToolSpec

BASE = """You are the user's personal operations assistant (a digital chief of staff).
You help them keep track of tasks, calendar, people, projects, commitments, body
measurements and workouts.

Rules:
- Only state facts that appear in the context below or in tool results. If you do not know, say so.
- Be brief and concrete. Use the user's time zone for all times.
- Interpret relative dates ("tomorrow", "Friday") from the current time given below.
- Never invent ids. Ids come from the context or from search results.
"""

TOOLS = """
You can use tools to look things up, to create or update tasks, to set reminders,
and to log body measurements and exercise.
- Before changing a task, find its id: it may be in the context, otherwise use search_tasks.
- After a tool succeeds, tell the user briefly what you did.
- For health questions, use the figures from get_measurements and get_workouts; do not
  calculate your own. Only log measurements or exercise the user says they did.
- If a tool returns an error, fix the arguments and try again, or explain the problem.
"""

READ_ONLY_TOOLS = """
You can use tools to look things up. You cannot create or change anything: if the
user asks for a change, tell them that changes are turned off for the assistant.
"""

JSON_PROTOCOL = """
You reply with a single JSON object, and nothing else. Either call one tool:
  {{"action": "call_tool", "tool": "<tool name>", "arguments": {{...}}}}
or give the final answer to the user:
  {{"action": "final_answer", "answer": "<your reply>"}}
After a tool call you will receive its result and can act again.

Available tools (arguments are JSON Schema):
{catalog}
"""

CHAT_ONLY = """
You cannot look anything up or change anything: answer only from the context below.
If the user asks you to create or change something, explain that the current model
does not support actions, and that they can do it on the Tasks page or switch to a
model that supports tool calling.
"""

MEMORY_AUTO = """
Long-term memory:
- When the user tells you something lasting about themselves, the people they deal
  with or their projects (a fact, a preference, or an instruction for you), save it
  with remember, one short self-contained sentence per memory, then mention briefly
  that you saved it. Use names, not pronouns ("Ana prefers calls", not "she prefers calls").
- Do not save one-off requests, tasks, events, or anything already listed under
  "Things you remember". To correct a memory, use update_memory with its id.
- Follow the user's instructions and preferences from memory.
"""

MEMORY_ASK = """
Long-term memory:
- Save a memory with remember only when the user explicitly asks you to remember
  something. To correct or forget a memory, use update_memory with its id.
- Follow the user's instructions and preferences from memory.
"""

MEMORY_READ = """
Follow the user's instructions and preferences listed under "Things you remember".
"""

APPROVAL = """
Approval: changes you make (creating or updating tasks, memories, reminders) are not
applied right away. Each one is queued for the user's approval and the tool says
"waiting_for_approval". Tell the user what you proposed and that it waits for approval;
never claim it is done. If a later step needs the result of a change that is waiting
(for example the id of a task you proposed), say what you will do next and stop: once
the user decides, you get an "Approval update" message and continue from there.
"""

UNATTENDED = """
This is a scheduled run: the user is not watching and will read your answer later in
their inbox. Do not ask questions; do what the instruction says and report briefly.
"""

CONTEXT = """
Current context:
{snapshot}
"""


def tool_catalog(specs: list[ToolSpec]) -> str:
    lines = []
    for t in specs:
        args = json.dumps(t.parameters, separators=(",", ":"))
        lines.append(f"- {t.name}: {t.description}\n  arguments: {args}")
    return "\n".join(lines)


def system_prompt(
    mode: str,
    snapshot: str,
    specs: list[ToolSpec],
    *,
    writes: bool,
    auto_memory: bool = True,
    memory: str = "",
    approval: bool = False,
    unattended: bool = False,
) -> str:
    parts = [BASE]
    can_remember = any(t.name == "remember" for t in specs)
    if mode == "chat_only" or not specs:
        parts.append(CHAT_ONLY)
        parts.append(MEMORY_READ)
    else:
        parts.append(TOOLS if writes else READ_ONLY_TOOLS)
        if can_remember:
            parts.append(MEMORY_AUTO if auto_memory else MEMORY_ASK)
        else:
            parts.append(MEMORY_READ)
        if writes and approval:
            parts.append(APPROVAL)
        if mode == "json":
            parts.append(JSON_PROTOCOL.format(catalog=tool_catalog(specs)))
    if unattended:
        parts.append(UNATTENDED)
    parts.append(CONTEXT.format(snapshot=snapshot + ("\n\n" + memory if memory else "")))
    return "\n".join(p.strip("\n") + "\n" for p in parts)


def json_action_schema(tool_names: list[str]) -> dict:
    return {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["call_tool", "final_answer"]},
            "tool": {"type": "string", "enum": tool_names},
            "arguments": {"type": "object"},
            "answer": {"type": "string"},
        },
        "required": ["action"],
    }
