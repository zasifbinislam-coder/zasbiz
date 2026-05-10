from __future__ import annotations

from ..notifications import notify
from .registry import tool


@tool(
    name="notify_operator",
    description=(
        "Send the operator a Windows toast notification. Use proactively when a long task "
        "finishes, when something needs attention, or when surfacing a finding from a "
        "scheduled task. Don't spam — reserve this for things the operator actually wants "
        "to be interrupted for."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "message": {"type": "string"},
            "urgent": {
                "type": "boolean",
                "default": False,
                "description": "Use a longer-lasting, audible toast for time-sensitive alerts.",
            },
        },
        "required": ["title", "message"],
    },
)
def notify_operator(title: str, message: str, urgent: bool = False) -> dict:
    delivered = notify(title, message, urgent=urgent)
    return {"delivered": delivered, "title": title, "urgent": urgent}
