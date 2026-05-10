from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


_PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Config:
    anthropic_api_key: str = field(default_factory=lambda: os.environ.get("ANTHROPIC_API_KEY", ""))
    model: str = field(default_factory=lambda: os.environ.get("ZASBIZ_MODEL", "claude-sonnet-4-6"))
    user_name: str = field(default_factory=lambda: os.environ.get("ZASBIZ_USER_NAME", "Sir"))
    log_dir: Path = field(default_factory=lambda: Path(os.environ.get("ZASBIZ_LOG_DIR", "./logs")))
    workspace_root: Path = field(
        default_factory=lambda: Path(os.environ.get("ZASBIZ_WORKSPACE_ROOT", str(Path.home())))
    )
    project_root: Path = field(default_factory=lambda: _PROJECT_ROOT)
    memory_db_path: Path = field(
        default_factory=lambda: Path(
            os.environ.get("ZASBIZ_MEMORY_DB", str(_PROJECT_ROOT / ".zasbiz_memory.db"))
        )
    )
    allowed_shell: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            cmd.strip().lower()
            for cmd in os.environ.get(
                "ZASBIZ_ALLOWED_SHELL",
                "git,python,pip,node,npm,dir,echo,where,whoami,hostname,ipconfig",
            ).split(",")
            if cmd.strip()
        )
    )
    max_tool_iterations: int = 12
    recall_top_k: int = 3

    def validate(self) -> None:
        if not self.anthropic_api_key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY missing. Copy .env.example to .env and fill it in."
            )
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.memory_db_path.parent.mkdir(parents=True, exist_ok=True)


CONFIG = Config()
