"""On-demand vision tools.

Returns MCP ImageContent so Claude (running in Claude Code) can natively see
what's on the operator's display. This is intentionally on-demand — the
operator (or a sub-agent) explicitly invokes it, never a continuous loop.
A continuous loop would burn the Max plan rate window.
"""
from __future__ import annotations

import base64
import logging
import os
import platform
from io import BytesIO

from mcp.types import ImageContent, TextContent

from .registry import tool

log = logging.getLogger("zasbiz.vision")

MAX_LONG_EDGE = int(os.environ.get("ZASBIZ_VISION_MAX_PX", "1280"))


def _capture_screen(monitor: int):
    """Capture a screenshot. Returns a PIL.Image.Image."""
    from PIL import ImageGrab

    if platform.system() != "Windows":
        return ImageGrab.grab()

    try:
        # all_screens=True works on Windows; falls back gracefully if not supported
        if monitor == 0:
            return ImageGrab.grab(all_screens=True)
        # mss is more reliable for per-monitor capture, but adding the dep just
        # for that is overkill. Stick with PIL's primary monitor for now.
        return ImageGrab.grab()
    except TypeError:
        return ImageGrab.grab()


@tool(
    name="see_my_screen",
    description=(
        "Capture a screenshot of the operator's display and return it so you can see "
        "exactly what they're looking at. Use proactively when the operator says 'this', "
        "'here', 'on screen', references something visible, or asks for help with a UI / "
        "code editor / browser tab. The image is delivered to you directly — examine it "
        "and answer. Do NOT call in a loop; one shot per actual question. Combine the "
        "screenshot with the operator's question in your reasoning."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": "What you're trying to figure out from the screenshot. Improves your own focus.",
            },
            "monitor": {
                "type": "integer",
                "default": 0,
                "description": "0 = all monitors stitched, 1 = primary only.",
            },
        },
        "required": ["question"],
    },
)
def see_my_screen(question: str, monitor: int = 0) -> list:
    img = _capture_screen(monitor)
    orig_size = img.size
    img.thumbnail((MAX_LONG_EDGE, MAX_LONG_EDGE))
    log.info("captured screen %s -> %s for question=%r", orig_size, img.size, question[:80])

    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    return [
        ImageContent(type="image", data=b64, mimeType="image/png"),
        TextContent(
            type="text",
            text=(
                f"[Screenshot of operator's display, originally {orig_size[0]}x{orig_size[1]}, "
                f"resized to {img.size[0]}x{img.size[1]} for transport.]\n\n"
                f"Operator's question: {question}"
            ),
        ),
    ]
