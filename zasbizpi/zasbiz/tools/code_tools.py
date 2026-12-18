from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from ..config import CONFIG
from ..security.permissions import confirm
from .registry import tool

# Patterns that warrant a confirmation before running, even from a "trusted" snippet.
# Conservative on purpose — Zasbiz can paste innocent code without prompting,
# but anything reaching for the OS / network / FS surface gets a y/N.
SENSITIVE_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bimport\s+os\b",
        r"\bfrom\s+os\b",
        r"\bimport\s+subprocess\b",
        r"\bfrom\s+subprocess\b",
        r"\bimport\s+shutil\b",
        r"\bfrom\s+shutil\b",
        r"\bimport\s+socket\b",
        r"\b__import__\s*\(",
        r"\beval\s*\(",
        r"\bexec\s*\(",
        r"\bopen\s*\([^)]*['\"]w",  # open(..., 'w...')
        r"\brequire\s*\(\s*['\"]child_process['\"]\s*\)",
        r"\brequire\s*\(\s*['\"]fs['\"]\s*\)",
        r"\bimport\s+\{[^}]*\}\s+from\s+['\"]node:",
    )
)


_SECRET_ENV = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL)", re.IGNORECASE)


def _scrubbed_env() -> dict:
    """Environment for snippets without API keys / tokens / passwords."""
    return {k: v for k, v in os.environ.items() if not _SECRET_ENV.search(k)}


def _scan_for_sensitive(code: str) -> list[str]:
    return [pat.pattern for pat in SENSITIVE_PATTERNS if pat.search(code)]


def _run_snippet(
    interpreter: str,
    code: str,
    suffix: str,
    *,
    timeout_seconds: int,
    label: str,
) -> dict:
    sensitive = _scan_for_sensitive(code)
    # The pattern scan is only a hint for the operator: it is trivially bypassed
    # (getattr, importlib, pathlib, string building ...), so it must not be what
    # decides whether code runs unreviewed. Snippets need operator confirmation
    # unless the operator explicitly opted in with ZASBIZ_TRUST_SNIPPETS=1.
    if os.environ.get("ZASBIZ_TRUST_SNIPPETS") != "1":
        preview = code if len(code) <= 600 else code[:600] + "\n... [truncated]"
        hint = (
            f" Sensitive APIs: {', '.join(sensitive[:3])}." if sensitive else ""
        )
        if not confirm(f"Run this {label} snippet?{hint}\n--- snippet ---\n{preview}\n---"):
            return {"error": "operator declined", "sensitive_patterns": sensitive}

    cwd = str(CONFIG.workspace_root.resolve())
    with tempfile.NamedTemporaryFile(
        "w", suffix=suffix, delete=False, encoding="utf-8"
    ) as fh:
        fh.write(code)
        snippet_path = fh.name

    try:
        proc = subprocess.run(
            [interpreter, snippet_path],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            env={**_scrubbed_env(), "PYTHONIOENCODING": "utf-8"},
        )
        return {
            "interpreter": interpreter,
            "cwd": cwd,
            "exit_code": proc.returncode,
            "stdout": proc.stdout[-8000:],
            "stderr": proc.stderr[-4000:],
            "sensitive_patterns": sensitive,
        }
    except FileNotFoundError:
        return {"error": f"{interpreter} not found on PATH"}
    except subprocess.TimeoutExpired:
        return {"error": f"timeout after {timeout_seconds}s"}
    finally:
        try:
            Path(snippet_path).unlink(missing_ok=True)
        except OSError:
            pass


@tool(
    name="run_python_snippet",
    description=(
        "Execute a Python snippet in a fresh subprocess (NOT the operator's main process). "
        "Uses the project's venv interpreter, runs in the workspace root, and captures "
        "stdout/stderr. Snippets that import os/subprocess/shutil/socket or use eval/exec "
        "trigger an operator confirmation before running. Use for quick calculations, data "
        "munging, API probes, etc. Don't use for long-lived servers."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "Python source to execute."},
            "timeout_seconds": {"type": "integer", "default": 30},
        },
        "required": ["code"],
    },
)
def run_python_snippet(code: str, timeout_seconds: int = 30) -> dict:
    return _run_snippet(
        sys.executable,
        code,
        suffix=".py",
        timeout_seconds=timeout_seconds,
        label="Python",
    )


@tool(
    name="run_node_snippet",
    description=(
        "Execute a JavaScript snippet via Node.js in a fresh subprocess. Captures "
        "stdout/stderr. Sensitive imports (fs, child_process, node: builtins) trigger "
        "operator confirmation. Requires Node on PATH."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "code": {"type": "string"},
            "timeout_seconds": {"type": "integer", "default": 30},
        },
        "required": ["code"],
    },
)
def run_node_snippet(code: str, timeout_seconds: int = 30) -> dict:
    return _run_snippet(
        "node",
        code,
        suffix=".js",
        timeout_seconds=timeout_seconds,
        label="Node",
    )
