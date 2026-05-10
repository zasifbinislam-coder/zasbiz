"""Bridge to Claude Code via `claude -p` subprocess.

We send the user's transcribed query to Claude Code in print mode and capture
the final text reply. Claude Code handles the LLM call (Max plan), routes
through Zasbiz's MCP tools as needed, and returns plain text.

Conversation continuity: by default each call is a fresh session. Pass
`continue_last=True` for follow-ups within the same wake-word interaction.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
from pathlib import Path

log = logging.getLogger("zasbiz.voice.bridge")


def _resolve_claude() -> str:
    """Find the claude executable. Prefer PATH, fall back to known install locations."""
    on_path = shutil.which("claude")
    if on_path:
        return on_path

    # Windows winget install
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        winget_root = Path(local_appdata) / "Microsoft" / "WinGet" / "Packages"
        if winget_root.exists():
            for sub in winget_root.glob("Anthropic.ClaudeCode_*"):
                candidate = sub / "claude.exe"
                if candidate.exists():
                    return str(candidate)

    # Linux / macOS common install locations
    home = Path(os.environ.get("HOME", ""))
    for candidate in (
        home / ".local" / "bin" / "claude",
        Path("/usr/local/bin/claude"),
        Path("/opt/homebrew/bin/claude"),
        home / ".npm-global" / "bin" / "claude",
    ):
        if candidate.exists():
            return str(candidate)

    raise FileNotFoundError(
        "claude executable not found on PATH or in known install locations"
    )


def ask_claude(prompt: str, *, continue_last: bool = False, timeout_s: int = 120) -> str:
    """Send a prompt to Claude Code in print mode. Returns the final text reply."""
    claude = _resolve_claude()
    # bypassPermissions: voice mode has no interactive UI to confirm tool calls,
    # so Claude Code would otherwise decline every MCP/built-in tool call.
    # Safety floor stays in place: zasbiz MCP tools still apply hard-deny
    # patterns + workspace jail + allow-list internally.
    args = [claude, "-p", "--permission-mode", "bypassPermissions", prompt]
    if continue_last:
        args.insert(1, "--continue")

    log.info("claude -p (continue=%s) chars=%d", continue_last, len(prompt))
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired:
        return "Apologies — that took longer than I had patience for. Try again?"
    except FileNotFoundError as e:
        return f"Couldn't reach Claude Code: {e}"

    if result.returncode != 0:
        log.warning("claude -p exit=%d stderr=%s", result.returncode, result.stderr[-500:])
        if result.stderr:
            return f"Claude Code returned an error: {result.stderr.strip()[:300]}"
        return "Claude Code returned an empty error. Try again?"

    return result.stdout.strip()
