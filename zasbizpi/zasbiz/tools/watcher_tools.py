from __future__ import annotations

from ..security.permissions import BROKER, Risk
from ..watchers import get_watchers
from .registry import tool


@tool(
    name="watch_directory",
    description=(
        "Start a recursive file-system watcher on a directory. When files inside it are "
        "created/modified/deleted/moved, the operator gets a Windows toast and the event is "
        "logged to memory. Watchers do NOT persist across Zasbiz restarts — re-register "
        "after each boot. Use for: monitoring downloads, watching a project folder for "
        "build outputs, or tracking changes in a sync directory."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "label": {
                "type": "string",
                "default": "",
                "description": "Friendly name for notifications and listings.",
            },
            "events": {
                "type": "array",
                "items": {
                    "type": "string",
                    "enum": ["created", "modified", "deleted", "moved"],
                },
                "default": ["created", "modified", "deleted", "moved"],
            },
        },
        "required": ["path"],
    },
)
def watch_directory(path: str, label: str = "", events: list[str] | None = None) -> dict:
    decision = BROKER.evaluate_path(path, write=False)
    if decision.risk == Risk.DENY:
        return {"error": decision.reason}
    try:
        return get_watchers().watch(path, label=label, events=events)
    except ValueError as e:
        return {"error": str(e)}


@tool(
    name="list_watchers",
    description="List every active file-system watcher with id, path, label, and event types.",
    input_schema={"type": "object", "properties": {}, "required": []},
)
def list_watchers() -> dict:
    watches = get_watchers().list()
    return {"count": len(watches), "watchers": watches}


@tool(
    name="unwatch",
    description="Stop a directory watcher by id. Idempotent.",
    input_schema={
        "type": "object",
        "properties": {"watch_id": {"type": "string"}},
        "required": ["watch_id"],
    },
)
def unwatch(watch_id: str) -> dict:
    return {"watch_id": watch_id, "removed": get_watchers().unwatch(watch_id)}
