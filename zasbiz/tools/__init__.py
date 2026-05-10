from __future__ import annotations

import importlib
import pkgutil

from .registry import REGISTRY, tool

__all__ = ["REGISTRY", "tool"]


def _autoload_tool_modules() -> None:
    """Import every sibling module so its @tool decorators register."""
    for module_info in pkgutil.iter_modules(__path__):
        name = module_info.name
        if name in {"registry"} or name.startswith("_"):
            continue
        importlib.import_module(f"{__name__}.{name}")


_autoload_tool_modules()
