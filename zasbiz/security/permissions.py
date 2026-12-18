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
        r"\bRemove-Item\b.*-Recurse",
        r"\bbcdedit\b",
        r"\bcurl\b[^|]*\|\s*(sh|bash|powershell|pwsh|iex)\b",
        r"\b(iwr|Invoke-WebRequest|Invoke-Expression|iex)\b",
    )
)

# Interpreters / launchers / downloaders: running any of these is arbitrary code
# execution, so they are NEVER silent even if someone puts them in ZASBIZ_ALLOWED_SHELL.
ALWAYS_CONFIRM_HEADS: frozenset[str] = frozenset({
    "python", "python3", "py", "pip", "pip3", "node", "npm", "npx", "pnpm", "yarn",
    "powershell", "pwsh", "cmd", "bash", "sh", "wsl", "curl", "wget", "certutil",
    "bitsadmin", "mshta", "rundll32", "regsvr32", "wscript", "cscript", "reg",
    "schtasks", "sc", "taskkill", "start", "msiexec", "ssh", "scp", "ftp", "telnet",
})

# Characters that chain/redirect/substitute in cmd.exe and POSIX shells. A command
# containing any of them is not "just the allow-listed program".
SHELL_META = re.compile(r"[&|;<>`\n\r^]|\$\(|%[^%\s]+%|\$\{")

# git subcommands that only read state. Others (push, commit, config, clone, ...)
# change things or can run hooks/helpers, so they need confirmation.
GIT_READONLY = frozenset({"status", "log", "diff", "show", "branch", "rev-parse", "describe", "ls-files", "blame"})
GIT_DANGEROUS_ARGS = re.compile(r"(^|\s)(-c\b|--exec-path|--upload-pack|--receive-pack|--config|--output|-o\b|--ext-diff|--textconv)", re.IGNORECASE)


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

        head = Path(tokens[0].strip('"\'')).name.lower()
        for suffix in (".exe", ".cmd", ".bat", ".com", ".ps1"):
            head = head.removesuffix(suffix)

        if head in ALWAYS_CONFIRM_HEADS:
            return Decision(Risk.CONFIRM, f"'{head}' can execute arbitrary code")

        if head not in self.allowed_shell:
            return Decision(
                Risk.CONFIRM,
                f"'{head}' is not on the allow-list ({sorted(self.allowed_shell)})",
            )

        if SHELL_META.search(stripped):
            return Decision(
                Risk.CONFIRM,
                f"'{head}' is allow-listed but the command chains/redirects/substitutes "
                "(& | ; < > ` $( %VAR%) and could run something else",
            )

        if head == "git":
            sub = next((t for t in tokens[1:] if not t.startswith("-")), "")
            rest = " ".join(tokens[1:])
            if sub not in GIT_READONLY or GIT_DANGEROUS_ARGS.search(rest):
                return Decision(Risk.CONFIRM, f"git '{sub or rest}' is not a read-only git command")

        return Decision(Risk.SAFE, f"'{head}' is allow-listed")

    # ---------- filesystem ----------
    def evaluate_path(self, path: str | Path, *, write: bool) -> Decision:
        try:
            target = Path(path).expanduser().resolve()
        except (OSError, ValueError) as e:
            return Decision(Risk.DENY, f"invalid path: {e}")

        # Refuse to touch the .env or anything that smells like a secret store.
        sensitive_names = {
            "id_rsa", "id_ed25519", "id_ecdsa", ".aws", ".ssh", ".gnupg", ".netrc",
            ".npmrc", ".pypirc", ".git-credentials", ".docker", ".kube", ".claude",
            "credentials", "credentials.json", "secrets.json", "token.json",
        }
        for part in target.parts:
            low = part.lower()
            if (
                low in sensitive_names
                or low == ".env"
                or low.startswith(".env.") and low != ".env.example"
                or low.endswith((".pem", ".key", ".pfx", ".p12", ".kdbx"))
            ):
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
