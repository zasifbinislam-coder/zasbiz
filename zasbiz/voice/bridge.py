"""Bridge to Claude Code via `claude -p` subprocess.

We send the user's transcribed query to Claude Code in print mode and capture
the final text reply. Claude Code handles the LLM call (Max plan), routes
through Zasbiz's MCP tools as needed, and returns plain text.

Conversation continuity: by default each call is a fresh session. Pass
`continue_last=True` for follow-ups within the same wake-word interaction.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Callable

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


def _model_args() -> list[str]:
    """Return ['--model', '<id>'] if ZASBIZ_CLAUDE_MODEL is set, else []."""
    model = os.environ.get("ZASBIZ_CLAUDE_MODEL", "").strip()
    if model:
        return ["--model", model]
    return []


def ask_claude(prompt: str, *, continue_last: bool = False, timeout_s: int = 120) -> str:
    """Send a prompt to Claude Code in print mode. Returns the final text reply."""
    claude = _resolve_claude()
    # bypassPermissions: voice mode has no interactive UI to confirm tool calls,
    # so Claude Code would otherwise decline every MCP/built-in tool call.
    # Safety floor stays in place: zasbiz MCP tools still apply hard-deny
    # patterns + workspace jail + allow-list internally.
    # Prompt goes via stdin (not argv) — avoids Windows ~32K argv limit and the
    # "long prompt" warning Claude Code emits when the argv prompt is large.
    args = [claude, "-p", "--permission-mode", "bypassPermissions", *_model_args()]
    if continue_last:
        args.insert(1, "--continue")

    log.info("claude -p (continue=%s) chars=%d", continue_last, len(prompt))

    # On Windows, when invoked from pythonw (no console), some claude config paths
    # need an explicit hidden window so the subprocess doesn't fail trying to allocate one.
    creationflags = 0
    if os.name == "nt":
        creationflags = 0x08000000  # CREATE_NO_WINDOW

    # Strip ANTHROPIC_API_KEY so claude falls back to Max-plan OAuth.
    # The MCP/UI/voice processes set a stub API key for their own config validation;
    # if claude.exe inherits that stub it tries to use it as a real API key and fails.
    sub_env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}

    try:
        result = subprocess.run(
            args,
            input=prompt,  # pipe via stdin instead of argv
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            creationflags=creationflags,
            env=sub_env,
        )
    except subprocess.TimeoutExpired:
        return "Apologies — that took longer than I had patience for. Try again?"
    except FileNotFoundError as e:
        return f"Couldn't reach Claude Code: {e}"

    if result.returncode != 0:
        # Claude in -p mode sometimes prints errors to stdout (auth/quota/permission
        # issues especially); include both streams + the exit code so we can diagnose.
        stderr_tail = (result.stderr or "").strip()[-600:]
        stdout_tail = (result.stdout or "").strip()[-600:]
        log.warning(
            "claude -p exit=%d | stdout=%s | stderr=%s",
            result.returncode,
            stdout_tail,
            stderr_tail,
        )
        parts: list[str] = [f"Claude Code exited with code {result.returncode}."]
        if stderr_tail:
            parts.append(f"stderr: {stderr_tail}")
        if stdout_tail:
            parts.append(f"stdout: {stdout_tail}")
        if not stderr_tail and not stdout_tail:
            parts.append(
                "No output captured. Likely causes: not logged in (run 'claude' once "
                "to OAuth), Max plan rate window hit, Claude Code update needed, "
                "or pythonw subprocess can't reach claude.exe."
            )
        return " | ".join(parts)

    return result.stdout.strip()


def _extract_rate_limit(evt: dict) -> dict | None:
    """Pull rate-limit info out of a stream event if present.

    Claude Code's stream-json emits events like:
      {"type":"rate_limit_event","rate_limit_info":{
         "status":"allowed"|"limited","resetsAt":<unix>,
         "rateLimitType":"five_hour","overageStatus":"rejected"|"allowed",...}}
    We only care about transitions to a degraded state.
    """
    if not isinstance(evt, dict):
        return None
    if evt.get("type") != "rate_limit_event":
        return None
    info = evt.get("rate_limit_info") or {}
    return {
        "status": info.get("status"),
        "resets_at": info.get("resetsAt"),
        "type": info.get("rateLimitType"),
        "overage_status": info.get("overageStatus"),
        "overage_disabled_reason": info.get("overageDisabledReason"),
    }


# Module-level rate-limit observation, accessible to UI without callback plumbing.
_LAST_RATE_LIMIT: dict | None = None
_LAST_RATE_LIMIT_SEEN_AT: float = 0.0


def get_last_rate_limit() -> tuple[dict | None, float]:
    """Return (info, seen_at_epoch) for the most recent rate_limit_event observed.

    UI polls this to show a banner when claude is hitting limits.
    """
    return _LAST_RATE_LIMIT, _LAST_RATE_LIMIT_SEEN_AT


def _record_rate_limit(info: dict) -> None:
    global _LAST_RATE_LIMIT, _LAST_RATE_LIMIT_SEEN_AT
    import time as _t

    _LAST_RATE_LIMIT = info
    _LAST_RATE_LIMIT_SEEN_AT = _t.time()
    log.info("rate-limit event: %s", info)


def _extract_text(evt: dict) -> tuple[str | None, bool]:
    """Pull text out of one streaming event.

    Returns (text, is_partial_delta). For partial deltas we append directly.
    For full-message snapshots the caller dedupes against the running buffer.
    Returns (None, False) for events that carry no displayable text (tool calls,
    system messages, etc.).
    """
    if not isinstance(evt, dict):
        return None, False

    t = evt.get("type")

    # --include-partial-messages emits raw Anthropic SSE wrapped as stream_event
    if t == "stream_event":
        inner = evt.get("event") or {}
        if inner.get("type") == "content_block_delta":
            delta = inner.get("delta") or {}
            if delta.get("type") == "text_delta":
                txt = delta.get("text")
                if isinstance(txt, str) and txt:
                    return txt, True
        return None, False

    # Per-turn assistant snapshot: full message at this turn so far
    if t == "assistant":
        msg = evt.get("message") or {}
        content = msg.get("content")
        if not isinstance(content, list):
            return None, False
        parts: list[str] = []
        for b in content:
            if isinstance(b, dict) and b.get("type") == "text":
                txt = b.get("text")
                if isinstance(txt, str):
                    parts.append(txt)
        joined = "".join(parts)
        return (joined, False) if joined else (None, False)

    return None, False


class StreamHandle:
    """Returned by ask_claude_stream so the UI can cancel an in-flight call."""

    def __init__(self, proc: subprocess.Popen) -> None:
        self._proc = proc
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True
        try:
            self._proc.kill()
        except Exception:  # noqa: BLE001
            pass


def ask_claude_stream(
    prompt: str,
    on_chunk: Callable[[str], None],
    *,
    continue_last: bool = False,
    timeout_s: int = 240,
    handle_sink: Callable[[StreamHandle], None] | None = None,
    force_claude: bool = False,
) -> str:
    """Stream a reply incrementally.

    Routing: when ZASBIZ_USE_OLLAMA_ROUTING=true, ollama is up, and the
    prompt is classified as tool-free, this calls the local Ollama model
    instead of `claude -p`. Saves Max-plan rate window. Otherwise (or on
    any failure), falls back to the Claude Code subprocess path.

    Pass `force_claude=True` to bypass Ollama entirely — needed for paths
    that require MCP tools (e.g. the IDE chat that asks Claude to write
    files into the workspace).

    `on_chunk(delta)` is called for each new piece of text as it arrives.
    Returns the full final text once the stream completes. If `handle_sink` is
    provided, it receives a StreamHandle the caller can use to cancel mid-stream.
    """
    # ---------- local Ollama routing (preferred when configured + classifier passes) ----------
    if force_claude:
        log.info("force_claude=True, skipping Ollama route")
    try:
        from . import ollama_bridge

        if not force_claude and ollama_bridge.should_route_local(prompt):
            log.info(
                "routing to local Ollama (%s) chars=%d",
                ollama_bridge.OLLAMA_MODEL,
                len(prompt),
            )
            try:
                full = ollama_bridge.stream_local(
                    prompt, on_chunk, timeout_s=timeout_s
                )
                if full:
                    return full
                log.warning("ollama returned empty; falling back to claude")
            except Exception as e:  # noqa: BLE001
                log.warning("ollama stream failed, falling back to claude: %s", e)
    except ImportError:
        pass

    claude = _resolve_claude()
    args = [
        claude, "-p",
        "--permission-mode", "bypassPermissions",
        "--output-format", "stream-json",
        "--include-partial-messages",
        "--verbose",
        *_model_args(),
    ]
    # prompt goes via stdin to avoid argv length limits / long-prompt warnings
    if continue_last:
        args.insert(1, "--continue")

    log.info("claude -p stream (continue=%s) chars=%d", continue_last, len(prompt))

    creationflags = 0
    if os.name == "nt":
        creationflags = 0x08000000  # CREATE_NO_WINDOW

    sub_env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}

    try:
        proc = subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
            env=sub_env,
            bufsize=1,
        )
    except FileNotFoundError as e:
        return f"Couldn't reach Claude Code: {e}"

    # Write prompt to stdin and close it so claude knows the input is complete.
    try:
        if proc.stdin is not None:
            proc.stdin.write(prompt)
            proc.stdin.close()
    except (BrokenPipeError, OSError) as e:
        log.warning("could not write prompt to claude stdin: %s", e)

    handle = StreamHandle(proc)
    if handle_sink is not None:
        try:
            handle_sink(handle)
        except Exception:  # noqa: BLE001
            log.exception("handle_sink raised")

    accumulated = ""
    stderr_buf: list[str] = []

    def _drain_stderr() -> None:
        try:
            for line in proc.stderr:  # type: ignore[union-attr]
                stderr_buf.append(line)
        except Exception:  # noqa: BLE001
            pass

    err_thread = threading.Thread(target=_drain_stderr, daemon=True)
    err_thread.start()

    timer: threading.Timer | None = None
    if timeout_s and timeout_s > 0:
        def _timeout_kill() -> None:
            log.warning("claude stream exceeded %ds — killing", timeout_s)
            handle.cancel()
        timer = threading.Timer(timeout_s, _timeout_kill)
        timer.daemon = True
        timer.start()

    try:
        for raw in proc.stdout:  # type: ignore[union-attr]
            if handle.cancelled:
                break
            line = raw.strip()
            if not line:
                continue
            try:
                evt = json.loads(line)
            except json.JSONDecodeError:
                continue

            # Also watch for rate-limit events so the UI can surface them
            rl = _extract_rate_limit(evt)
            if rl is not None:
                _record_rate_limit(rl)

            text, is_partial = _extract_text(evt)
            if not text:
                continue

            if is_partial:
                accumulated += text
                try:
                    on_chunk(text)
                except Exception:  # noqa: BLE001
                    log.exception("on_chunk raised")
            else:
                # Snapshot: emit only what's new beyond what we've already shown
                if text.startswith(accumulated):
                    delta = text[len(accumulated):]
                    if delta:
                        accumulated = text
                        try:
                            on_chunk(delta)
                        except Exception:  # noqa: BLE001
                            log.exception("on_chunk raised")
                elif text not in accumulated:
                    accumulated += text
                    try:
                        on_chunk(text)
                    except Exception:  # noqa: BLE001
                        log.exception("on_chunk raised")

        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        handle.cancel()
    finally:
        if timer is not None:
            timer.cancel()

    err_thread.join(timeout=1.0)

    if handle.cancelled and not accumulated:
        return "[cancelled]"
    if handle.cancelled:
        return accumulated.strip()

    if proc.returncode not in (0, None):
        stderr_tail = "".join(stderr_buf).strip()[-600:]
        log.warning("claude stream exit=%d stderr=%s", proc.returncode, stderr_tail)
        if not accumulated:
            return (
                f"Claude Code exited with code {proc.returncode}."
                + (f" stderr: {stderr_tail}" if stderr_tail else "")
            )

    return accumulated.strip()
