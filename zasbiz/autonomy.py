"""Always-on autonomy daemon.

Runs in the background (typically launched at user logon by Windows Task
Scheduler) so scheduled reminders/tools/shells fire even when no Claude Code
session is open. Cooperates with the MCP server's in-process scheduler via the
ownership lock in zasbiz/scheduler.py.

Run manually:
    python -m zasbiz.autonomy             # foreground, logs to stdout + file
    pythonw -m zasbiz.autonomy            # background, no console window
    python -m zasbiz.autonomy --status    # one-shot status check, then exit
"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
from pathlib import Path

# Memory init wants ANTHROPIC_API_KEY present; the daemon never makes API calls.
os.environ.setdefault("ANTHROPIC_API_KEY", "daemon-no-key-needed")

from .config import CONFIG  # noqa: E402
from .memory import get_memory  # noqa: E402
from .notifications import notify  # noqa: E402
from .scheduler import _read_owner_pid, get_scheduler  # noqa: E402

log = logging.getLogger("zasbiz.autonomy")

POLL_INTERVAL_S = 15
_stop = threading.Event()


def _setup_logging(verbose: bool) -> None:
    log_dir = CONFIG.project_root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        logging.FileHandler(log_dir / "zasbiz_autonomy.log", encoding="utf-8")
    ]
    if verbose:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        handlers=handlers,
    )


def _install_signals() -> None:
    def _stop_handler(signum, _frame):
        log.info("received signal %d, stopping", signum)
        _stop.set()

    for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _stop_handler)
            except (ValueError, OSError):
                pass


def _print_status() -> int:
    """One-shot: report ownership + active jobs, then exit."""
    mem = get_memory()
    sched = get_scheduler()
    active = sched.list_active()
    owner = _read_owner_pid()
    print(f"Zasbiz autonomy status")
    print(f"  this pid:         {os.getpid()}")
    print(f"  scheduler owner:  {owner}  (this process is {'OWNER' if sched.is_owner else 'DELEGATE'})")
    print(f"  memory db:        {mem.stats()['db_path']}")
    print(f"  active jobs:      {len(active)}")
    for j in active:
        print(f"    - {j['id']} | {j['kind']:<8} | next={j['next_run']} | fires={j['fire_count']} | note={j['note']!r}")
    sched.shutdown()
    mem.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Zasbiz autonomy daemon")
    parser.add_argument("--status", action="store_true", help="print one-shot status and exit")
    parser.add_argument("--foreground", action="store_true", help="also log to stdout")
    parser.add_argument("--no-toast", action="store_true", help="skip the startup notification")
    args = parser.parse_args()

    _setup_logging(verbose=args.foreground or args.status)

    if args.status:
        return _print_status()

    log.info("=" * 60)
    log.info("Zasbiz autonomy daemon starting | pid=%d", os.getpid())

    mem = get_memory()
    sched = get_scheduler()
    active = sched.list_active()
    log.info(
        "memory online | scheduler=%s | active jobs=%d",
        "OWNER" if sched.is_owner else "DELEGATE",
        len(active),
    )

    if not args.no_toast:
        if sched.is_owner:
            notify("Zasbiz autonomy online", f"{len(active)} job(s) scheduled")
        else:
            notify(
                "Zasbiz autonomy idle",
                f"another scheduler is active (pid={_read_owner_pid()})",
            )

    _install_signals()

    log.info("entering poll loop (interval=%ds)", POLL_INTERVAL_S)
    try:
        while not _stop.is_set():
            try:
                if sched.is_owner:
                    sched.sync_from_db()
                else:
                    # Try to acquire ownership periodically — the previous owner
                    # may have died.
                    fresh = get_scheduler()  # singleton, no-op
                    if not fresh.is_owner:
                        # Re-check if owner is alive; if not, recreate
                        owner_pid = _read_owner_pid()
                        if owner_pid is None:
                            log.info("no owner detected on poll; will reclaim on next restart")
            except Exception:  # noqa: BLE001
                log.exception("poll iteration failed")
            _stop.wait(POLL_INTERVAL_S)
    except KeyboardInterrupt:
        pass

    log.info("shutting down")
    try:
        sched.shutdown()
    except Exception:  # noqa: BLE001
        pass
    try:
        mem.close()
    except Exception:  # noqa: BLE001
        pass
    log.info("daemon stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
