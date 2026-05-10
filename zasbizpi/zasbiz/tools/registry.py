from __future__ import annotations

import json
import logging
import traceback
from dataclasses import dataclass
from typing import Any, Callable

log = logging.getLogger("zasbiz.tools")

ToolFn = Callable[..., Any]


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    fn: ToolFn

    def to_anthropic(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool {tool.name!r} already registered")
        self._tools[tool.name] = tool

    def all(self) -> list[Tool]:
        return list(self._tools.values())

    def schemas(self) -> list[dict[str, Any]]:
        return [t.to_anthropic() for t in self._tools.values()]

    def dispatch(self, name: str, arguments: dict[str, Any]) -> Any:
        """Dispatch a tool call. Tools may return:

        - str: passed through verbatim
        - dict / scalar: JSON-encoded
        - list: assumed to be a list of MCP Content objects (text/image/etc.)
                — passed through to the MCP layer untouched
        """
        tool = self._tools.get(name)
        if tool is None:
            return json.dumps({"error": f"unknown tool: {name}"})
        try:
            log.info("tool=%s args=%s", name, arguments)
            result = tool.fn(**arguments)
            if isinstance(result, list):
                return result  # MCP content list — let the server pass it through
            return result if isinstance(result, str) else json.dumps(result, default=str)
        except Exception as e:
            log.exception("tool %s failed", name)
            return json.dumps(
                {"error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc(limit=3)}
            )


REGISTRY = ToolRegistry()


def tool(*, name: str, description: str, input_schema: dict[str, Any]) -> Callable[[ToolFn], ToolFn]:
    def decorator(fn: ToolFn) -> ToolFn:
        REGISTRY.register(Tool(name=name, description=description, input_schema=input_schema, fn=fn))
        return fn

    return decorator
