from __future__ import annotations

import os
import platform
import subprocess
from datetime import datetime
from pathlib import Path

import psutil

from ..security.permissions import BROKER, Risk, confirm
from .registry import tool


@tool(
    name="get_system_status",
    description=(
        "Return a snapshot of host machine status: OS, CPU%, RAM usage, disk usage, uptime. "
        "Use this when the operator asks about system health, performance, or current load."
    ),
    input_schema={"type": "object", "properties": {}, "required": []},
)
def get_system_status() -> dict:
    boot = datetime.fromtimestamp(psutil.boot_time())
    vm = psutil.virtual_memory()
    du = psutil.disk_usage(str(Path.home().anchor or "/"))
    return {
        "os": f"{platform.system()} {platform.release()}",
        "host": platform.node(),
        "cpu_percent": psutil.cpu_percent(interval=0.3),
        "ram": {
            "used_gb": round(vm.used / 1e9, 2),
            "total_gb": round(vm.total / 1e9, 2),
            "percent": vm.percent,
        },
        "disk_root": {
            "used_gb": round(du.used / 1e9, 2),
            "total_gb": round(du.total / 1e9, 2),
            "percent": du.percent,
        },
        "uptime_hours": round((datetime.now() - boot).total_seconds() / 3600, 2),
        "now": datetime.now().isoformat(timespec="seconds"),
    }


@tool(
    name="list_directory",
    description=(
        "List entries in a directory on the operator's machine. "
        "Read-only; safe to call freely. Returns name, type, size for each entry."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Absolute or ~-relative directory path."},
            "show_hidden": {"type": "boolean", "default": False},
        },
        "required": ["path"],
    },
)
def list_directory(path: str, show_hidden: bool = False) -> dict:
    decision = BROKER.evaluate_path(path, write=False)
    if decision.risk == Risk.DENY:
        return {"error": decision.reason}

    target = Path(path).expanduser().resolve()
    if not target.exists():
        return {"error": f"path not found: {target}"}
    if not target.is_dir():
        return {"error": f"not a directory: {target}"}

    entries = []
    for entry in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if not show_hidden and entry.name.startswith("."):
            continue
        try:
            size = entry.stat().st_size if entry.is_file() else None
        except OSError:
            size = None
        entries.append(
            {
                "name": entry.name,
                "type": "dir" if entry.is_dir() else "file",
                "size_bytes": size,
            }
        )
    return {"path": str(target), "count": len(entries), "entries": entries}


@tool(
    name="read_text_file",
    description=(
        "Read a UTF-8 text file from disk and return its contents. "
        "Cap at ~200 KB; for larger files, ask the operator first."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "max_bytes": {"type": "integer", "default": 200_000},
        },
        "required": ["path"],
    },
)
def read_text_file(path: str, max_bytes: int = 200_000) -> dict:
    decision = BROKER.evaluate_path(path, write=False)
    if decision.risk == Risk.DENY:
        return {"error": decision.reason}

    target = Path(path).expanduser().resolve()
    if not target.is_file():
        return {"error": f"not a file: {target}"}

    data = target.read_bytes()[: max_bytes + 1]
    truncated = len(data) > max_bytes
    text = data[:max_bytes].decode("utf-8", errors="replace")
    return {"path": str(target), "truncated": truncated, "content": text}


@tool(
    name="run_shell",
    description=(
        "Execute a shell command on the operator's Windows machine and return stdout/stderr. "
        "Allow-listed commands run silently; anything else requires explicit operator confirmation. "
        "Use for git, python, pip, dir, etc. Never use for destructive operations."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "The full command line."},
            "cwd": {"type": "string", "description": "Working directory.", "default": ""},
            "timeout_seconds": {"type": "integer", "default": 60},
        },
        "required": ["command"],
    },
)
def run_shell(command: str, cwd: str = "", timeout_seconds: int = 60) -> dict:
    decision = BROKER.evaluate_shell(command)
    if decision.risk == Risk.DENY:
        return {"error": f"denied: {decision.reason}"}
    if decision.risk == Risk.CONFIRM:
        if not confirm(f"Run shell command? {command!r}  ({decision.reason})"):
            return {"error": "operator declined"}

    workdir = cwd or os.getcwd()
    try:
        proc = subprocess.run(
            command,
            cwd=workdir,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
        return {
            "command": command,
            "cwd": workdir,
            "exit_code": proc.returncode,
            "stdout": proc.stdout[-8000:],
            "stderr": proc.stderr[-4000:],
        }
    except subprocess.TimeoutExpired:
        return {"error": f"timeout after {timeout_seconds}s", "command": command}


@tool(
    name="open_application",
    description=(
        "Open an application, file, or URL using the OS shell association. "
        "Examples: 'notepad' / 'chrome' / 'C:/path/to/file.pdf' / 'https://youtube.com'. "
        "The operator's default app handles each target (URLs open in the default "
        "browser). Hard-deny patterns still apply if the target looks like a "
        "destructive shell command. Cross-platform: uses os.startfile on Windows, "
        "xdg-open on Linux, open on macOS."
    ),
    input_schema={
        "type": "object",
        "properties": {"target": {"type": "string"}},
        "required": ["target"],
    },
)
def open_application(target: str) -> dict:
    # Refuse anything that smells like a shell injection / destructive op
    decision = BROKER.evaluate_shell(target)
    if decision.risk == Risk.DENY:
        return {"error": f"refused: {decision.reason}"}

    system = platform.system()
    try:
        if system == "Windows":
            os.startfile(target)  # type: ignore[attr-defined]
        elif system == "Linux":
            subprocess.Popen(
                ["xdg-open", target],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        elif system == "Darwin":  # macOS
            subprocess.Popen(
                ["open", target],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        else:
            return {"error": f"unsupported platform: {system}"}
        return {"opened": target, "platform": system}
    except (OSError, AttributeError, subprocess.SubprocessError) as e:
        return {"error": f"could not open {target!r}: {e}"}
