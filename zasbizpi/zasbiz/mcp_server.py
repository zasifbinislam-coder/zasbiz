"""Zasbiz as an MCP server.

Exposes every tool from the existing REGISTRY over MCP/stdio so Claude Code can call
them. Authentication and billing happen in Claude Code (Max plan). This process is
spawned by Claude Code as a subprocess for the duration of a chat session.

Run standalone for protocol smoke-testing:
    python -m zasbiz.mcp_server --probe
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path

# When Claude Code spawns this as a subprocess it doesn't set our project root on
# sys.path. Make the package importable regardless of where claude is invoked.
_HERE = Path(__file__).resolve().parent.parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from mcp.server import NotificationOptions, Server
from mcp.server.models import InitializationOptions
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

# Anthropic API key is not required when Zasbiz runs as an MCP server — Claude Code
# handles all LLM calls. Stub it so config.validate() doesn't bail out.
os.environ.setdefault("ANTHROPIC_API_KEY", "mcp-mode-no-key-needed")

from zasbiz.security.permissions import set_non_interactive  # noqa: E402
from zasbiz.tools import REGISTRY  # noqa: E402  (autoloads all tool modules)

# Background subsystems still get lazy-initialized when their tools are first called
# (memory on first remember/recall, scheduler on first schedule, watchers on first watch).

LOG_PATH = Path(_HERE) / "logs" / "zasbiz_mcp.log"
LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(LOG_PATH, encoding="utf-8")],
)
log = logging.getLogger("zasbiz.mcp")

# MCP server runs without an operator at the keyboard — confirm-tier actions in
# tool handlers must auto-decline instead of blocking on stdin. Claude Code handles
# user-facing permission gating; our broker handles hard-deny safety.
set_non_interactive(True)

server: Server = Server("zasbiz")


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name=t.name,
            description=t.description,
            inputSchema=t.input_schema,
        )
        for t in REGISTRY.all()
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict | None) -> list:
    args = arguments or {}
    log.info("call_tool %s args=%s", name, args)
    result = REGISTRY.dispatch(name, args)
    # If a tool returns a list, assume it's already MCP Content (text/image/etc.)
    if isinstance(result, list):
        return result
    if not isinstance(result, str):
        result = json.dumps(result, default=str)
    return [TextContent(type="text", text=result)]


async def _run_stdio() -> None:
    log.info(
        "Zasbiz MCP server starting | tools=%d | python=%s",
        len(REGISTRY.all()),
        sys.executable,
    )
    async with stdio_server() as (read, write):
        await server.run(
            read,
            write,
            InitializationOptions(
                server_name="zasbiz",
                server_version="0.1.0",
                capabilities=server.get_capabilities(
                    notification_options=NotificationOptions(),
                    experimental_capabilities={},
                ),
            ),
        )


def _probe() -> int:
    """Lightweight self-check: list tool names + descriptions, no stdio loop."""
    print(f"zasbiz MCP server | tools registered: {len(REGISTRY.all())}")
    for t in REGISTRY.all():
        print(f"  - {t.name}: {t.description.splitlines()[0][:90]}")
    return 0


def main() -> int:
    if "--probe" in sys.argv:
        return _probe()
    asyncio.run(_run_stdio())
    return 0


if __name__ == "__main__":
    sys.exit(main())
