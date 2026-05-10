"""Self-healing code execution.

`run_with_self_correction(code, language)` runs a snippet, and if it errors,
asks Claude (via a `claude -p` subprocess on the Max plan — zero per-call cost)
to patch it and retries. Bounded by max_attempts so we don't spiral.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from .registry import REGISTRY, tool

log = logging.getLogger("zasbiz.correction")

LANGUAGE_TO_TOOL = {
    "python": "run_python_snippet",
    "node": "run_node_snippet",
    "javascript": "run_node_snippet",
    "shell": "run_shell",
}

CODE_FENCE = re.compile(
    r"^\s*```(?:[a-zA-Z0-9_+-]*)?\s*\n(.*?)\n\s*```\s*$",
    re.DOTALL,
)


def _strip_fences(text: str) -> str:
    """If Claude returned ```python ... ``` style fences, peel them off."""
    m = CODE_FENCE.match(text)
    return m.group(1) if m else text.strip()


def _looks_failed(result: dict[str, Any]) -> bool:
    if "error" in result and not result.get("exit_code"):
        return True
    exit_code = result.get("exit_code")
    if exit_code is not None and exit_code != 0:
        return True
    stderr = (result.get("stderr") or "").strip()
    # Treat warnings as fine; real tracebacks / errors as failure.
    failure_markers = ("traceback", "error:", "exception", "syntaxerror", "fatal")
    if any(m in stderr.lower() for m in failure_markers):
        return True
    return False


def _run_snippet(language: str, code: str, timeout_seconds: int) -> dict[str, Any]:
    tool_name = LANGUAGE_TO_TOOL[language]
    if tool_name == "run_shell":
        args = {"command": code, "timeout_seconds": timeout_seconds}
    else:
        args = {"code": code, "timeout_seconds": timeout_seconds}
    raw = REGISTRY.dispatch(tool_name, args)
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"error": "could not parse runner output", "raw": raw}
    return raw


def _ask_claude_to_fix(language: str, code: str, last_result: dict[str, Any]) -> str:
    from ..voice.bridge import ask_claude

    err = (last_result.get("stderr") or last_result.get("error") or "").strip()
    out = (last_result.get("stdout") or "").strip()
    prompt = (
        f"You are debugging a {language} snippet that failed when executed.\n"
        f"Return ONLY the corrected raw code — no markdown fences, no explanation, "
        f"no preamble, just the fixed code that I will run verbatim.\n\n"
        f"--- failing code ---\n{code}\n\n"
        f"--- stderr ---\n{err[:1500]}\n\n"
        f"--- stdout ---\n{out[:600]}\n"
    )
    reply = ask_claude(prompt, timeout_s=180)
    return _strip_fences(reply)


@tool(
    name="run_with_self_correction",
    description=(
        "Execute a code snippet with automatic error correction. If the snippet "
        "fails (non-zero exit, traceback, or thrown exception), Zasbiz asks Claude "
        "via a `claude -p` subprocess (Max plan, zero per-call cost) to fix it, "
        "and retries — up to max_attempts. Returns the full attempt history including "
        "every code revision and outcome. Languages: python, node, shell. Don't use "
        "for long-running servers; max_attempts must be 1-5."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "code": {"type": "string"},
            "language": {
                "type": "string",
                "enum": ["python", "node", "javascript", "shell"],
                "default": "python",
            },
            "max_attempts": {"type": "integer", "default": 3, "minimum": 1, "maximum": 5},
            "timeout_seconds": {"type": "integer", "default": 30},
        },
        "required": ["code"],
    },
)
def run_with_self_correction(
    code: str,
    language: str = "python",
    max_attempts: int = 3,
    timeout_seconds: int = 30,
) -> dict:
    if language not in LANGUAGE_TO_TOOL:
        return {"error": f"unsupported language: {language}"}
    max_attempts = max(1, min(5, max_attempts))

    history: list[dict[str, Any]] = []
    current_code = code

    for attempt in range(1, max_attempts + 1):
        log.info("attempt %d/%d for %s snippet", attempt, max_attempts, language)
        result = _run_snippet(language, current_code, timeout_seconds)
        record = {
            "attempt": attempt,
            "code": current_code,
            "exit_code": result.get("exit_code"),
            "stdout": (result.get("stdout") or "")[:1200],
            "stderr": (result.get("stderr") or "")[:1200],
            "error": result.get("error"),
        }
        history.append(record)

        if not _looks_failed(result):
            return {
                "success": True,
                "attempts": attempt,
                "final_code": current_code,
                "final_output": result.get("stdout"),
                "history": history,
            }

        if attempt == max_attempts:
            break

        log.info("attempt %d failed, asking Claude for a patch...", attempt)
        try:
            fixed = _ask_claude_to_fix(language, current_code, result)
        except Exception as e:  # noqa: BLE001
            log.exception("fix request failed")
            history[-1]["fix_error"] = f"{type(e).__name__}: {e}"
            break

        if not fixed.strip() or fixed.strip() == current_code.strip():
            history[-1]["fix_error"] = "Claude returned empty or unchanged code"
            break
        current_code = fixed

    return {
        "success": False,
        "attempts": len(history),
        "final_code": current_code,
        "history": history,
        "reason": "max_attempts reached without a clean run"
        if len(history) >= max_attempts
        else "fix loop aborted",
    }
