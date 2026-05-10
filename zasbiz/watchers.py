from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from .memory import get_memory
from .notifications import notify

log = logging.getLogger("zasbiz.watcher")

VALID_EVENTS = {"created", "modified", "deleted", "moved"}


class _ZasbizHandler(FileSystemEventHandler):
    def __init__(self, label: str, watch_id: str, events: set[str]) -> None:
        super().__init__()
        self.label = label
        self.watch_id = watch_id
        self.events = events

    def on_any_event(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        if event.event_type not in self.events:
            return
        log.info(
            "watcher fire | id=%s | label=%s | %s | %s",
            self.watch_id,
            self.label,
            event.event_type,
            event.src_path,
        )
        notify(
            f"Zasbiz watcher: {self.label or self.watch_id}",
            f"{event.event_type}: {event.src_path}",
        )
        try:
            mem = get_memory()
            mem.log_turn(
                "system",
                f"[watcher {self.watch_id} '{self.label}'] {event.event_type}: {event.src_path}",
            )
        except Exception:  # noqa: BLE001
            pass


class WatcherRegistry:
    """In-process recursive directory watchers. Not persisted across restarts."""

    def __init__(self) -> None:
        self.observer = Observer()
        self.observer.start()
        self._watches: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._next_id = 1

    def watch(
        self, path: str, label: str = "", events: list[str] | None = None
    ) -> dict[str, Any]:
        target = Path(path).expanduser().resolve()
        if not target.is_dir():
            raise ValueError(f"not a directory: {target}")

        events_set = set(events or list(VALID_EVENTS))
        unknown = events_set - VALID_EVENTS
        if unknown:
            raise ValueError(f"unknown event types: {unknown}")

        with self._lock:
            wid = f"w{self._next_id:03d}"
            self._next_id += 1
            handler = _ZasbizHandler(label or str(target), wid, events_set)
            watch_obj = self.observer.schedule(handler, str(target), recursive=True)
            self._watches[wid] = {
                "id": wid,
                "path": str(target),
                "label": label,
                "events": sorted(events_set),
                "_handle": watch_obj,
            }

        return {
            "id": wid,
            "path": str(target),
            "label": label,
            "events": sorted(events_set),
        }

    def unwatch(self, watch_id: str) -> bool:
        with self._lock:
            entry = self._watches.pop(watch_id, None)
        if not entry:
            return False
        try:
            self.observer.unschedule(entry["_handle"])
        except Exception:  # noqa: BLE001
            pass
        return True

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {k: v for k, v in entry.items() if not k.startswith("_")}
                for entry in self._watches.values()
            ]

    def shutdown(self) -> None:
        try:
            self.observer.stop()
            self.observer.join(timeout=2)
        except Exception:  # noqa: BLE001
            pass


_INSTANCE: WatcherRegistry | None = None


def get_watchers() -> WatcherRegistry:
    global _INSTANCE
    if _INSTANCE is None:
        _INSTANCE = WatcherRegistry()
    return _INSTANCE
