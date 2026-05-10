from __future__ import annotations

import os
import platform

import psutil

from ..security.permissions import confirm
from .registry import tool

# Processes Zasbiz must never touch — protect the operator's session.
# Names are matched case-insensitively against psutil's reported process name.
_WINDOWS_PROTECTED = {
    "system", "system idle process", "smss.exe", "csrss.exe", "wininit.exe",
    "winlogon.exe", "services.exe", "lsass.exe", "fontdrvhost.exe",
    "dwm.exe", "explorer.exe", "svchost.exe", "registry", "memory compression",
    "ntoskrnl.exe", "powershell.exe", "pwsh.exe", "cmd.exe", "conhost.exe",
}
_LINUX_PROTECTED = {
    "init", "systemd", "kthreadd", "ksoftirqd", "migration",
    "rcu_sched", "watchdog", "sshd", "dbus-daemon", "NetworkManager",
    "wpa_supplicant", "udevd", "systemd-journald", "systemd-logind",
    "pulseaudio", "pipewire", "Xorg", "Xwayland",
}
PROTECTED_NAMES = (
    _WINDOWS_PROTECTED if platform.system() == "Windows" else _LINUX_PROTECTED
)


@tool(
    name="list_processes",
    description=(
        "List the top N running processes by the requested sort key. "
        "Use 'cpu' or 'memory' to find resource hogs. Returns pid, name, cpu%, RSS in MB."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "sort_by": {
                "type": "string",
                "enum": ["cpu", "memory", "name"],
                "default": "memory",
            },
            "top": {"type": "integer", "default": 15},
            "name_filter": {
                "type": "string",
                "description": "Optional substring to filter process names.",
            },
        },
        "required": [],
    },
)
def list_processes(sort_by: str = "memory", top: int = 15, name_filter: str = "") -> dict:
    procs: list[dict] = []
    # First pass primes cpu_percent; second pass reads it.
    for p in psutil.process_iter(attrs=["pid", "name"]):
        try:
            p.cpu_percent(None)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    psutil.cpu_percent(interval=0.2)
    for p in psutil.process_iter(attrs=["pid", "name", "memory_info"]):
        try:
            info = p.info
            name = (info.get("name") or "").strip()
            if name_filter and name_filter.lower() not in name.lower():
                continue
            mem = info.get("memory_info")
            procs.append(
                {
                    "pid": info["pid"],
                    "name": name,
                    "cpu_percent": p.cpu_percent(None),
                    "rss_mb": round((mem.rss if mem else 0) / 1e6, 1),
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    keys = {"cpu": "cpu_percent", "memory": "rss_mb", "name": "name"}
    key = keys.get(sort_by, "rss_mb")
    reverse = key != "name"
    procs.sort(key=lambda d: d[key], reverse=reverse)
    return {"sort_by": sort_by, "count": len(procs), "top": procs[:top]}


@tool(
    name="kill_process",
    description=(
        "Terminate a process by PID. ALWAYS prompts for operator confirmation. "
        "Refuses to kill protected system processes (explorer, lsass, csrss, etc.) "
        "or Zasbiz's own process."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "pid": {"type": "integer"},
            "force": {
                "type": "boolean",
                "default": False,
                "description": "Use SIGKILL/TerminateProcess instead of graceful terminate.",
            },
        },
        "required": ["pid"],
    },
)
def kill_process(pid: int, force: bool = False) -> dict:
    if pid == os.getpid():
        return {"error": "refusing to kill Zasbiz's own process"}

    try:
        proc = psutil.Process(pid)
        name = proc.name()
    except psutil.NoSuchProcess:
        return {"error": f"no process with pid {pid}"}
    except psutil.AccessDenied:
        return {"error": f"access denied for pid {pid}"}

    if name.lower() in PROTECTED_NAMES:
        return {"error": f"refusing to kill protected process {name!r} (pid={pid})"}

    verb = "force-kill" if force else "terminate"
    if not confirm(f"{verb} {name} (pid={pid})?"):
        return {"error": "operator declined"}

    try:
        if force:
            proc.kill()
        else:
            proc.terminate()
        try:
            proc.wait(timeout=5)
            status = "exited"
        except psutil.TimeoutExpired:
            status = "still running after 5s"
        return {"pid": pid, "name": name, "action": verb, "status": status}
    except psutil.AccessDenied:
        return {"error": f"access denied terminating pid {pid}"}
