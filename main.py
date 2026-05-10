from __future__ import annotations

import logging
import sys
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt

from zasbiz.brain import Brain
from zasbiz.config import CONFIG

console = Console()


def _setup_logging() -> None:
    CONFIG.log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(Path(CONFIG.log_dir) / "zasbiz.log", encoding="utf-8")],
    )


def banner() -> None:
    console.print(
        Panel.fit(
            "[bold cyan]ZASBIZ[/]  [dim]· online ·[/]\n"
            f"[dim]model:[/] {CONFIG.model}    "
            f"[dim]operator:[/] {CONFIG.user_name}    "
            f"[dim]workspace:[/] {CONFIG.workspace_root}",
            border_style="cyan",
        )
    )
    console.print("[dim]Type 'exit' or Ctrl-C to disconnect.[/]\n")


def main() -> int:
    try:
        CONFIG.validate()
    except RuntimeError as e:
        console.print(f"[red]config error:[/] {e}")
        return 2

    _setup_logging()
    banner()
    brain = Brain()

    try:
        while True:
            try:
                user = Prompt.ask("[bold green]you[/]").strip()
            except (EOFError, KeyboardInterrupt):
                console.print("\n[cyan]Zasbiz:[/] Until next time.")
                return 0
            if not user:
                continue
            if user.lower() in {"exit", "quit", ":q"}:
                console.print("[cyan]Zasbiz:[/] Powering down. Goodnight.")
                return 0

            try:
                reply = brain.ask(user)
            except KeyboardInterrupt:
                console.print("\n[yellow]· interrupted ·[/]")
                continue
            except Exception as e:  # noqa: BLE001
                console.print(f"[red]Zasbiz error:[/] {type(e).__name__}: {e}")
                continue

            console.print(f"\n[bold cyan]Zasbiz:[/] {reply}\n")
    finally:
        brain.shutdown()


if __name__ == "__main__":
    sys.exit(main())
