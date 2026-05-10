from __future__ import annotations

import logging
import re
import shlex
import threading
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from ..config import CONFIG

log = logging.getLogger("zasbiz.security")

_THREAD_LOCAL = threading.local()


def set_non_interactive(value: bool) -> None:
    """Mark the current thread as non-interactive (e.g. running inside a scheduled job).

    When set, confirm() declines instead of blocking on stdin. Background jobs that
    would otherwise prompt the operator silently fail closed — safer default for autonomy.
    """
    _THREAD_LOCAL.non_interactive = value


def is_non_interactive() -> bool:
    return getattr(_THREAD_LOCAL, "non_interactive", False)


class Risk(str, Enum):
    SAFE = "safe"
    CONFIRM = "confirm"
    DENY = "deny"


# Patterns that should never run, no matter what.
HARD_DENY_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\brm\s+-rf\b",
        r"\bdel\s+/[sf]\b",
        r"\bformat\s+[a-z]:",
        r"\bmkfs\b",
        r"\bdd\s+if=",
        r":\(\)\s*\{.*\};:",  # fork bomb
        r"\bshutdown\b",
        r"\breg\s+delete\b",
        r"\bnet\s+user\s+.*\s+/delete\b",
        r"\bcipher\s+/w\b",
        r"\bdiskpart\b",
        r"\bvssadmin\s+delete\b",
    )
)


@dataclass
class Decision:
    risk: Risk
    reason: str


class PermissionBroker:
    """Single choke point for any action that touches the system."""

    def __init__(self) -> None:
        self.allowed_shell: set[str] = set(CONFIG.allowed_shell)
        self.workspace_root: Path = CONFIG.workspace_root.resolve()

    # ---------- shell ----------
    def evaluate_shell(self, command: str) -> Decision:
        stripped = command.strip()
        if not stripped:
            return Decision(Risk.DENY, "empty command")

        for pat in HARD_DENY_PATTERNS:
            if pat.search(stripped):
                return Decision(Risk.DENY, f"blocked by hard-deny pattern: {pat.pattern}")

        try:
            tokens = shlex.split(stripped, posix=False)
        except ValueError as e:
            return Decision(Risk.DENY, f"unparseable command: {e}")

        if not tokens:
            return Decision(Risk.DENY, "no tokens")

        head = Path(tokens[0]).name.lower()
        head = head.removesuffix(".exe").removesuffix(".cmd").removesuffix(".bat")

        if head not in self.allowed_shell:
            return Decision(
                Risk.CONFIRM,
                f"'{head}' is not on the allow-list ({sorted(self.allowed_shell)})",
            )

        return Decision(Risk.SAFE, f"'{head}' is allow-listed")

    # ---------- filesystem ----------
    def evaluate_path(self, path: str | Path, *, write: bool) -> Decision:
        try:
            target = Path(path).expanduser().resolve()
        except (OSError, ValueError) as e:
            return Decision(Risk.DENY, f"invalid path: {e}")

        # Refuse to touch the .env or anything that smells like a secret store.
        sensitive = {".env", "id_rsa", "id_ed25519", ".aws", ".ssh"}
        if any(part in sensitive for part in target.parts):
            return Decision(Risk.DENY, f"path looks sensitive: {target}")

        if not write:
            return Decision(Risk.SAFE, f"read access to {target}")

        try:
            target.relative_to(self.workspace_root)
        except ValueError:
            return Decision(
                Risk.CONFIRM,
                f"write target {target} is outside workspace root {self.workspace_root}",
            )
        return Decision(Risk.SAFE, f"write inside workspace: {target}")


BROKER = PermissionBroker()


def confirm(prompt: str) -> bool:
    """Interactive y/n confirmation for CONFIRM-tier actions.

    In non-interactive contexts (background scheduler threads, watchers) declines
    instead of blocking on stdin — fail closed is the right default for autonomy.
    """
    if is_non_interactive():
        log.info("non-interactive: declining %r", prompt)
        return False
    try:
        ans = input(f"\n[zasbiz:confirm] {prompt} [y/N] ").strip().lower()
    except EOFError:
        return False
    return ans in {"y", "yes"}
