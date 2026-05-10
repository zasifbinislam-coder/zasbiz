from __future__ import annotations

from pathlib import Path

from ..security.permissions import BROKER, Risk, confirm
from .registry import tool


@tool(
    name="write_text_file",
    description=(
        "Create or overwrite a UTF-8 text file. Routed through the permission broker: "
        "writes inside the workspace root run silently; outside it requires confirmation; "
        "secret-store paths (.env, .ssh, .aws, id_rsa) are denied. "
        "If the file exists, the operator is asked before overwriting."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute or ~-relative file path."},
            "content": {"type": "string"},
        },
        "required": ["path", "content"],
    },
)
def write_text_file(path: str, content: str) -> dict:
    decision = BROKER.evaluate_path(path, write=True)
    if decision.risk == Risk.DENY:
        return {"error": decision.reason}
    if decision.risk == Risk.CONFIRM and not confirm(f"Write to {path}? ({decision.reason})"):
        return {"error": "operator declined"}

    target = Path(path).expanduser().resolve()
    if target.exists() and target.is_file():
        if not confirm(f"{target} exists ({target.stat().st_size} bytes). Overwrite?"):
            return {"error": "operator declined overwrite"}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return {"path": str(target), "bytes_written": len(content.encode("utf-8"))}


@tool(
    name="edit_text_file",
    description=(
        "Surgically replace an exact substring in a UTF-8 text file. The old_string must "
        "match exactly once in the file unless replace_all=true. Prefer this over "
        "write_text_file for targeted edits — preserves the rest of the file."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "old_string": {"type": "string", "description": "The exact text to replace."},
            "new_string": {"type": "string", "description": "The replacement."},
            "replace_all": {"type": "boolean", "default": False},
        },
        "required": ["path", "old_string", "new_string"],
    },
)
def edit_text_file(
    path: str, old_string: str, new_string: str, replace_all: bool = False
) -> dict:
    decision = BROKER.evaluate_path(path, write=True)
    if decision.risk == Risk.DENY:
        return {"error": decision.reason}
    if decision.risk == Risk.CONFIRM and not confirm(f"Edit {path}? ({decision.reason})"):
        return {"error": "operator declined"}

    target = Path(path).expanduser().resolve()
    if not target.is_file():
        return {"error": f"not a file: {target}"}
    if old_string == new_string:
        return {"error": "old_string and new_string are identical"}

    text = target.read_text(encoding="utf-8")
    occurrences = text.count(old_string)
    if occurrences == 0:
        return {"error": "old_string not found in file"}
    if occurrences > 1 and not replace_all:
        return {
            "error": f"old_string matches {occurrences} times — pass replace_all=true or include more context"
        }

    new_text = text.replace(old_string, new_string)
    target.write_text(new_text, encoding="utf-8")
    return {
        "path": str(target),
        "replacements": occurrences if replace_all else 1,
        "bytes_after": len(new_text.encode("utf-8")),
    }


@tool(
    name="append_text_file",
    description="Append text to a UTF-8 file. Creates the file (and parent dirs) if missing.",
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"},
            "newline": {"type": "boolean", "default": True, "description": "Prepend a newline if the file is non-empty."},
        },
        "required": ["path", "content"],
    },
)
def append_text_file(path: str, content: str, newline: bool = True) -> dict:
    decision = BROKER.evaluate_path(path, write=True)
    if decision.risk == Risk.DENY:
        return {"error": decision.reason}
    if decision.risk == Risk.CONFIRM and not confirm(f"Append to {path}? ({decision.reason})"):
        return {"error": "operator declined"}

    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    prefix = ""
    if newline and target.is_file() and target.stat().st_size > 0:
        if not target.read_bytes().endswith(b"\n"):
            prefix = "\n"
    with target.open("a", encoding="utf-8") as fh:
        fh.write(prefix + content)
    return {"path": str(target), "appended_bytes": len((prefix + content).encode("utf-8"))}


@tool(
    name="create_directory",
    description="Create a directory (and any missing parents). Idempotent.",
    input_schema={
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    },
)
def create_directory(path: str) -> dict:
    decision = BROKER.evaluate_path(path, write=True)
    if decision.risk == Risk.DENY:
        return {"error": decision.reason}
    if decision.risk == Risk.CONFIRM and not confirm(f"Create directory {path}? ({decision.reason})"):
        return {"error": "operator declined"}

    target = Path(path).expanduser().resolve()
    existed = target.exists()
    target.mkdir(parents=True, exist_ok=True)
    return {"path": str(target), "created": not existed}
