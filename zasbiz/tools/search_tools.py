from __future__ import annotations

import re
from pathlib import Path

from ..config import CONFIG
from ..security.permissions import BROKER, Risk
from .registry import tool

# Defaults for content search — keep ripgrep-like sensibility without the dep.
SKIP_DIRS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".mypy_cache",
    ".pytest_cache", "dist", "build", ".next", ".idea", ".vscode", ".chroma",
}
TEXT_EXTENSIONS = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".yaml", ".yml", ".toml",
    ".md", ".txt", ".html", ".css", ".scss", ".sql", ".sh", ".ps1", ".bat",
    ".ini", ".cfg", ".env.example", ".rs", ".go", ".java", ".kt", ".c", ".h",
    ".cpp", ".hpp", ".rb", ".php", ".lua",
}


def _resolve_root(path: str | None) -> Path:
    if path:
        return Path(path).expanduser().resolve()
    return CONFIG.workspace_root.resolve()


@tool(
    name="find_files",
    description=(
        "Find files in a directory tree by glob pattern. Returns relative paths. "
        "Skips common noise directories (.git, node_modules, __pycache__, etc.)."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "pattern": {
                "type": "string",
                "description": "Glob pattern, e.g. '**/*.py', 'src/**/test_*.py'.",
            },
            "root": {
                "type": "string",
                "description": "Root directory. Defaults to workspace root.",
            },
            "max_results": {"type": "integer", "default": 200},
        },
        "required": ["pattern"],
    },
)
def find_files(pattern: str, root: str | None = None, max_results: int = 200) -> dict:
    base = _resolve_root(root)
    decision = BROKER.evaluate_path(base, write=False)
    if decision.risk == Risk.DENY:
        return {"error": decision.reason}
    if not base.is_dir():
        return {"error": f"not a directory: {base}"}

    matches: list[str] = []
    for hit in base.glob(pattern):
        if any(part in SKIP_DIRS for part in hit.parts):
            continue
        if hit.is_file():
            matches.append(str(hit.relative_to(base)))
            if len(matches) >= max_results:
                break
    return {"root": str(base), "pattern": pattern, "count": len(matches), "matches": matches}


@tool(
    name="grep_in_files",
    description=(
        "Search file contents for a regex pattern across a directory tree. "
        "Returns up to max_results hits with file path, line number, and matching line. "
        "Use this to locate where symbols are defined, where strings appear, or where "
        "a pattern occurs across the codebase."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "pattern": {
                "type": "string",
                "description": "Python-flavored regex.",
            },
            "root": {"type": "string", "description": "Root dir; defaults to workspace root."},
            "file_glob": {
                "type": "string",
                "description": "Optional glob to restrict files (e.g. '**/*.py').",
                "default": "**/*",
            },
            "case_insensitive": {"type": "boolean", "default": False},
            "max_results": {"type": "integer", "default": 100},
        },
        "required": ["pattern"],
    },
)
def grep_in_files(
    pattern: str,
    root: str | None = None,
    file_glob: str = "**/*",
    case_insensitive: bool = False,
    max_results: int = 100,
) -> dict:
    base = _resolve_root(root)
    decision = BROKER.evaluate_path(base, write=False)
    if decision.risk == Risk.DENY:
        return {"error": decision.reason}
    if not base.is_dir():
        return {"error": f"not a directory: {base}"}

    try:
        flags = re.IGNORECASE if case_insensitive else 0
        regex = re.compile(pattern, flags)
    except re.error as e:
        return {"error": f"invalid regex: {e}"}

    hits: list[dict] = []
    files_scanned = 0
    for path in base.glob(file_glob):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() not in TEXT_EXTENSIONS:
            continue
        files_scanned += 1
        try:
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                for lineno, line in enumerate(fh, 1):
                    if regex.search(line):
                        hits.append(
                            {
                                "file": str(path.relative_to(base)),
                                "line": lineno,
                                "text": line.rstrip("\n")[:300],
                            }
                        )
                        if len(hits) >= max_results:
                            return {
                                "root": str(base),
                                "files_scanned": files_scanned,
                                "truncated": True,
                                "hits": hits,
                            }
        except OSError:
            continue
    return {
        "root": str(base),
        "files_scanned": files_scanned,
        "truncated": False,
        "hits": hits,
    }
