from __future__ import annotations

import logging
import platform
import shutil
import subprocess

log = logging.getLogger("zasbiz.notify")

_BACKEND: str | None = None
_Notification = None
_audio = None

_SYSTEM = platform.system()

if _SYSTEM == "Windows":
    try:
        from winotify import Notification, audio  # type: ignore[import-not-found]

        _Notification = Notification
        _audio = audio
        _BACKEND = "winotify"
    except ImportError:
        _BACKEND = None
elif _SYSTEM == "Linux":
    # libnotify (notify-send) is the standard Linux desktop notification path.
    # On Raspberry Pi OS it's typically pre-installed; if not: apt install libnotify-bin
    if shutil.which("notify-send"):
        _BACKEND = "libnotify"


def _notify_libnotify(title: str, message: str, *, urgent: bool) -> bool:
    try:
        subprocess.run(
            [
                "notify-send",
                "--app-name=Zasbiz",
                "--urgency=" + ("critical" if urgent else "normal"),
                "--expire-time=" + ("8000" if urgent else "4000"),
                title[:128],
                message[:512],
            ],
            check=False,
            capture_output=True,
            timeout=5,
        )
        return True
    except (subprocess.SubprocessError, FileNotFoundError, OSError) as e:
        log.warning("notify-send failed (%s) — falling back to log", e)
        return False


def notify(title: str, message: str, *, urgent: bool = False) -> bool:
    """Send a desktop notification. Returns True if a real toast was shown.

    Falls back silently to a log line if no backend is available — never raises.
    Backends: winotify (Windows), libnotify (Linux), log-only (everything else).
    """
    if _BACKEND == "winotify" and _Notification is not None and _audio is not None:
        try:
            n = _Notification(
                app_id="Zasbiz",
                title=title[:64],
                msg=message[:256],
                duration="long" if urgent else "short",
            )
            try:
                n.set_audio(_audio.Default if urgent else _audio.IM, loop=False)
            except Exception:  # noqa: BLE001
                pass
            n.show()
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("winotify failed (%s) — falling back to log", e)

    if _BACKEND == "libnotify":
        if _notify_libnotify(title, message, urgent=urgent):
            return True

    log.info("[notify] %s — %s", title, message)
    return False
