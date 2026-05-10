from __future__ import annotations

import json
import logging
import os
import threading
import uuid
from typing import Any

import psutil
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger

from .config import CONFIG
from .memory import get_memory
from .notifications import notify
from .security.permissions import set_non_interactive

log = logging.getLogger("zasbiz.scheduler")

SCHEDULER_SCHEMA = """
CREATE TABLE IF NOT EXISTS scheduled_tasks (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    trigger TEXT NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    last_fired_at TEXT,
    fire_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    active INTEGER NOT NULL DEFAULT 1
);
"""

LOCK_PATH = CONFIG.project_root / ".scheduler_owner.pid"


def _build_trigger(spec: dict[str, Any]):
    kind = spec.get("type")
    if kind == "cron":
        return CronTrigger(**spec.get("fields", {}))
    if kind == "date":
        return DateTrigger(run_date=spec["run_at"])
    if kind == "interval":
        fields = {k: v for k, v in spec.items() if k != "type"}
        return IntervalTrigger(**fields)
    raise ValueError(f"unknown trigger type: {kind!r} (use cron|date|interval)")


def _alive(pid: int) -> bool:
    try:
        p = psutil.Process(pid)
        return p.is_running() and p.status() != psutil.STATUS_ZOMBIE
    except (psutil.NoSuchProcess, psutil.AccessDenied, ValueError, OSError):
        return False


def _read_owner_pid() -> int | None:
    try:
        return int(LOCK_PATH.read_text().strip())
    except (FileNotFoundError, ValueError, OSError):
        return None


class Scheduler:
    """Background APScheduler + SQLite persistence + cooperative ownership.

    Two modes:
      - OWNER: this process holds the lock file and runs APScheduler in-process.
        It restores persisted jobs on startup, fires them when due, and accepts
        new jobs added by sibling processes via sync_from_db().
      - DELEGATE: another process owns the schedule. We don't start APScheduler;
        schedule() / cancel() still write to the SQLite source-of-truth so the
        owner picks them up on its next sync.

    The lock is per-PID; if an owner crashes without releasing, the next
    process taking the lock detects the dead PID and reclaims ownership.
    """

    def __init__(self) -> None:
        self._lock_db = threading.Lock()
        self._init_schema()
        self._am_owner = self._take_lock()

        if self._am_owner:
            self.aps: BackgroundScheduler | None = BackgroundScheduler(
                daemon=True, timezone="UTC"
            )
            self._restore_persisted()
            self.aps.start()
            log.info(
                "scheduler online as OWNER pid=%d (%d job(s) restored)",
                os.getpid(),
                len(self.aps.get_jobs()),
            )
        else:
            self.aps = None
            log.info(
                "scheduler online in DELEGATE mode (owner pid=%s)",
                _read_owner_pid(),
            )

    @property
    def is_owner(self) -> bool:
        return self._am_owner

    # ---------- lock ----------
    def _take_lock(self) -> bool:
        existing = _read_owner_pid()
        if existing is not None and existing != os.getpid() and _alive(existing):
            return False
        try:
            LOCK_PATH.write_text(str(os.getpid()))
            return True
        except OSError as e:
            log.warning("could not write scheduler lock %s: %s", LOCK_PATH, e)
            return False

    def _release_lock(self) -> None:
        try:
            if _read_owner_pid() == os.getpid():
                LOCK_PATH.unlink(missing_ok=True)
        except OSError:
            pass

    # ---------- schema / restore ----------
    def _init_schema(self) -> None:
        mem = get_memory()
        mem.conn.executescript(SCHEDULER_SCHEMA)
        mem.conn.commit()

    def _restore_persisted(self) -> None:
        assert self.aps is not None
        mem = get_memory()
        cur = mem.conn.execute(
            "SELECT id, kind, payload, trigger FROM scheduled_tasks WHERE active=1"
        )
        for tid, kind, payload, trigger_spec in cur.fetchall():
            try:
                self.aps.add_job(
                    self._fire,
                    trigger=_build_trigger(json.loads(trigger_spec)),
                    id=tid,
                    args=[tid, kind, json.loads(payload)],
                    replace_existing=True,
                    misfire_grace_time=300,
                )
            except Exception as e:  # noqa: BLE001
                log.warning("could not restore task %s: %s", tid, e)

    def sync_from_db(self) -> int:
        """Owner-only: scan DB for active jobs not currently in APScheduler, register them.

        The autonomy daemon polls this so jobs scheduled by an MCP/voice session
        (delegate) get picked up without restarting the daemon. Returns count added.
        """
        if not self._am_owner or self.aps is None:
            return 0

        mem = get_memory()
        cur = mem.conn.execute(
            "SELECT id, kind, payload, trigger FROM scheduled_tasks WHERE active=1"
        )
        existing_ids = {j.id for j in self.aps.get_jobs()}
        added = 0
        for tid, kind, payload, trigger_spec in cur.fetchall():
            if tid in existing_ids:
                continue
            try:
                self.aps.add_job(
                    self._fire,
                    trigger=_build_trigger(json.loads(trigger_spec)),
                    id=tid,
                    args=[tid, kind, json.loads(payload)],
                    replace_existing=True,
                    misfire_grace_time=300,
                )
                added += 1
            except Exception as e:  # noqa: BLE001
                log.warning("sync_from_db: failed to add %s: %s", tid, e)
        if added:
            log.info("sync_from_db: registered %d new job(s)", added)
        return added

    # ---------- public API ----------
    def schedule(
        self, kind: str, payload: dict[str, Any], trigger: dict[str, Any], note: str = ""
    ) -> str:
        if kind not in {"reminder", "tool", "shell"}:
            raise ValueError(f"unknown kind: {kind}")
        # Validate trigger eagerly so bad specs don't silently persist.
        trigger_obj = _build_trigger(trigger)

        tid = uuid.uuid4().hex[:10]
        with self._lock_db:
            mem = get_memory()
            mem.conn.execute(
                "INSERT INTO scheduled_tasks (id, kind, payload, trigger, note) "
                "VALUES (?, ?, ?, ?, ?)",
                (tid, kind, json.dumps(payload), json.dumps(trigger), note),
            )
            mem.conn.commit()
            if self._am_owner and self.aps is not None:
                self.aps.add_job(
                    self._fire,
                    trigger=trigger_obj,
                    id=tid,
                    args=[tid, kind, payload],
                    misfire_grace_time=300,
                )
            else:
                log.info(
                    "delegate-mode schedule %s (will be picked up by owner pid=%s)",
                    tid,
                    _read_owner_pid(),
                )
        return tid

    def cancel(self, task_id: str) -> bool:
        if self._am_owner and self.aps is not None:
            try:
                self.aps.remove_job(task_id)
            except Exception:  # noqa: BLE001
                pass
        with self._lock_db:
            mem = get_memory()
            cur = mem.conn.execute(
                "UPDATE scheduled_tasks SET active=0 WHERE id=? AND active=1", (task_id,)
            )
            mem.conn.commit()
            return cur.rowcount > 0

    def list_active(self) -> list[dict[str, Any]]:
        mem = get_memory()
        cur = mem.conn.execute(
            "SELECT id, kind, payload, trigger, note, created_at, "
            "last_fired_at, fire_count, last_error "
            "FROM scheduled_tasks WHERE active=1 ORDER BY created_at"
        )
        out: list[dict[str, Any]] = []
        for row in cur.fetchall():
            tid = row[0]
            next_run: str | None = None
            if self._am_owner and self.aps is not None:
                try:
                    job = self.aps.get_job(tid)
                    if job and job.next_run_time:
                        next_run = job.next_run_time.isoformat()
                except Exception:
                    pass
            out.append(
                {
                    "id": tid,
                    "kind": row[1],
                    "payload": json.loads(row[2]),
                    "trigger": json.loads(row[3]),
                    "note": row[4],
                    "created_at": row[5],
                    "last_fired_at": row[6],
                    "fire_count": row[7],
                    "last_error": row[8],
                    "next_run": next_run,
                    "owner_pid": _read_owner_pid(),
                }
            )
        return out

    # ---------- handler ----------
    def _fire(self, tid: str, kind: str, payload: dict[str, Any]) -> None:
        log.info("firing scheduled task %s (kind=%s)", tid, kind)
        set_non_interactive(True)
        error: str | None = None
        try:
            if kind == "reminder":
                title = payload.get("title", "Zasbiz reminder")
                message = payload.get("message", "")
                notify(title, message)
                summary = f"[scheduled reminder] {title} — {message}"
            elif kind == "tool":
                from .tools import REGISTRY

                tool_name = payload["name"]
                tool_args = payload.get("args", {})
                result = REGISTRY.dispatch(tool_name, tool_args)
                preview = result if isinstance(result, str) else json.dumps(result)
                notify(f"Zasbiz: {tool_name}", preview[:200])
                summary = f"[scheduled tool] {tool_name}({tool_args}) → {preview[:400]}"
            elif kind == "shell":
                from .tools.system_tools import run_shell

                result = run_shell(payload["command"])
                notify(
                    "Zasbiz: scheduled shell",
                    f"exit={result.get('exit_code')}: {payload['command']}",
                )
                summary = (
                    f"[scheduled shell] {payload['command']} → "
                    f"exit={result.get('exit_code')}"
                )
            else:
                summary = f"[scheduled {kind}] (unknown kind)"
        except Exception as e:  # noqa: BLE001
            error = f"{type(e).__name__}: {e}"
            summary = f"[scheduled {kind}] FAILED — {error}"
            log.exception("scheduled task %s failed", tid)
        finally:
            set_non_interactive(False)

        try:
            mem = get_memory()
            mem.log_turn("system", summary)
            mem.conn.execute(
                "UPDATE scheduled_tasks SET "
                "last_fired_at = strftime('%Y-%m-%dT%H:%M:%fZ','now'), "
                "fire_count = fire_count + 1, "
                "last_error = ? "
                "WHERE id = ?",
                (error, tid),
            )
            mem.conn.commit()
        except Exception:  # noqa: BLE001
            log.exception("could not record fire for %s", tid)

    def shutdown(self) -> None:
        if self.aps is not None:
            try:
                self.aps.shutdown(wait=False)
            except Exception:  # noqa: BLE001
                pass
        if self._am_owner:
            self._release_lock()


_INSTANCE: Scheduler | None = None


def get_scheduler() -> Scheduler:
    global _INSTANCE
    if _INSTANCE is None:
        _INSTANCE = Scheduler()
    return _INSTANCE
