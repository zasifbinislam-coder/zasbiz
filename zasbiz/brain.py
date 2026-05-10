from __future__ import annotations

import logging
from typing import Any

from anthropic import Anthropic
from anthropic.types import Message

from .config import CONFIG
from .memory import get_memory
from .persona import build_system_prompt
from .tools import REGISTRY

log = logging.getLogger("zasbiz.brain")


def _format_facts(facts: dict[str, str]) -> str:
    if not facts:
        return ""
    lines = ["", "# Persisted facts about the operator and prior context"]
    for k, v in facts.items():
        lines.append(f"- **{k}**: {v}")
    return "\n".join(lines) + "\n"


class Brain:
    """The agentic loop: user input → Claude → tools → Claude → ... → final reply."""

    def __init__(self) -> None:
        CONFIG.validate()
        self.client = Anthropic(api_key=CONFIG.anthropic_api_key)
        self.memory = get_memory()
        # Eagerly start the background scheduler so persisted jobs resume firing.
        # Watchers stay lazy — only spun up when the operator asks.
        from .scheduler import get_scheduler

        self.scheduler = get_scheduler()
        self.system_prompt = build_system_prompt() + _format_facts(self.memory.all_facts())
        self.history: list[dict[str, Any]] = []

    def _call_model(self) -> Message:
        return self.client.messages.create(
            model=CONFIG.model,
            max_tokens=4096,
            system=self.system_prompt,
            tools=REGISTRY.schemas(),
            messages=self.history,
        )

    def ask(self, user_input: str) -> str:
        self.history.append({"role": "user", "content": user_input})
        self.memory.log_turn("user", user_input)

        for _ in range(CONFIG.max_tool_iterations):
            response = self._call_model()
            self.history.append({"role": "assistant", "content": response.content})
            self.memory.log_turn("assistant", [b.model_dump() for b in response.content])

            if response.stop_reason != "tool_use":
                return "".join(
                    block.text for block in response.content if block.type == "text"
                ).strip()

            tool_results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                log.info("dispatch %s", block.name)
                result = REGISTRY.dispatch(block.name, dict(block.input))
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result,
                    }
                )

            self.history.append({"role": "user", "content": tool_results})
            self.memory.log_turn("tool_results", tool_results)

        return "I exhausted my tool-call budget without arriving at an answer. Standing by."

    def shutdown(self) -> None:
        # Stop background subsystems in reverse-init order: watchers, scheduler, memory.
        import zasbiz.watchers as watchers_module

        if watchers_module._INSTANCE is not None:
            try:
                watchers_module._INSTANCE.shutdown()
            except Exception:  # noqa: BLE001
                pass
        try:
            self.scheduler.shutdown()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.memory.close()
        except Exception:  # noqa: BLE001
            pass
