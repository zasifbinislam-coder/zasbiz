from __future__ import annotations

from typing import Any

from ..scheduler import get_scheduler
from .registry import tool

_TRIGGER_HELP = (
    "Trigger formats: "
    "(1) one-shot: {\"type\":\"date\",\"run_at\":\"2026-05-15T14:30:00\"} "
    "(ISO 8601, local time). "
    "(2) recurring cron: {\"type\":\"cron\",\"fields\":{\"hour\":9,\"minute\":0,"
    "\"day_of_week\":\"mon-fri\"}} (any APScheduler cron field works). "
    "(3) interval: {\"type\":\"interval\",\"minutes\":30} "
    "(seconds/minutes/hours/days; combine freely)."
)


@tool(
    name="schedule_reminder",
    description=(
        "Schedule a reminder. Fires a Windows toast notification when triggered, and logs "
        "to memory. Persists across Zasbiz restarts. " + _TRIGGER_HELP
    ),
    input_schema={
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "message": {"type": "string"},
            "trigger": {"type": "object"},
            "note": {
                "type": "string",
                "default": "",
                "description": "Optional human-readable label for list_scheduled_tasks.",
            },
        },
        "required": ["title", "message", "trigger"],
    },
)
def schedule_reminder(
    title: str, message: str, trigger: dict[str, Any], note: str = ""
) -> dict:
    try:
        sched = get_scheduler()
        tid = sched.schedule(
            "reminder", {"title": title, "message": message}, trigger, note
        )
        return {
            "id": tid,
            "kind": "reminder",
            "title": title,
            "trigger": trigger,
            "note": note,
        }
    except (ValueError, KeyError) as e:
        return {"error": f"bad schedule request: {e}"}


@tool(
    name="schedule_tool_call",
    description=(
        "Schedule any registered Zasbiz tool to run at a future time. Result is logged to "
        "memory and announced via toast. Persists across restarts. Use for periodic system "
        "checks, recurring data pulls, or maintenance tasks. The tool runs in a background "
        "thread with non-interactive mode set — confirm-tier actions auto-decline. "
        + _TRIGGER_HELP
    ),
    input_schema={
        "type": "object",
        "properties": {
            "tool_name": {"type": "string"},
            "tool_args": {"type": "object", "default": {}},
            "trigger": {"type": "object"},
            "note": {"type": "string", "default": ""},
        },
        "required": ["tool_name", "trigger"],
    },
)
def schedule_tool_call(
    tool_name: str,
    trigger: dict[str, Any],
    tool_args: dict[str, Any] | None = None,
    note: str = "",
) -> dict:
    try:
        sched = get_scheduler()
        tid = sched.schedule(
            "tool", {"name": tool_name, "args": tool_args or {}}, trigger, note
        )
        return {
            "id": tid,
            "kind": "tool",
            "tool_name": tool_name,
            "tool_args": tool_args or {},
            "trigger": trigger,
            "note": note,
        }
    except (ValueError, KeyError) as e:
        return {"error": f"bad schedule request: {e}"}


@tool(
    name="schedule_shell_command",
    description=(
        "Schedule a shell command to run later. Goes through the same allow-list / hard-deny "
        "filtering as run_shell. Confirm-tier commands auto-decline (background thread is "
        "non-interactive), so only explicitly allow-listed commands will fire unattended. "
        + _TRIGGER_HELP
    ),
    input_schema={
        "type": "object",
        "properties": {
            "command": {"type": "string"},
            "trigger": {"type": "object"},
            "note": {"type": "string", "default": ""},
        },
        "required": ["command", "trigger"],
    },
)
def schedule_shell_command(command: str, trigger: dict[str, Any], note: str = "") -> dict:
    try:
        sched = get_scheduler()
        tid = sched.schedule("shell", {"command": command}, trigger, note)
        return {
            "id": tid,
            "kind": "shell",
            "command": command,
            "trigger": trigger,
            "note": note,
        }
    except (ValueError, KeyError) as e:
        return {"error": f"bad schedule request: {e}"}


@tool(
    name="list_scheduled_tasks",
    description=(
        "List every active scheduled task with next-run time, fire count, last error if any."
    ),
    input_schema={"type": "object", "properties": {}, "required": []},
)
def list_scheduled_tasks() -> dict:
    sched = get_scheduler()
    tasks = sched.list_active()
    return {"count": len(tasks), "tasks": tasks}


@tool(
    name="cancel_scheduled_task",
    description="Cancel a scheduled task by id. Idempotent — already-cancelled tasks return cancelled=false.",
    input_schema={
        "type": "object",
        "properties": {"task_id": {"type": "string"}},
        "required": ["task_id"],
    },
)
def cancel_scheduled_task(task_id: str) -> dict:
    sched = get_scheduler()
    return {"task_id": task_id, "cancelled": sched.cancel(task_id)}
