"""Sci-fi Zasbiz UI — pywebview + HTML/CSS/JS frontend.

A separate launcher (`python -m zasbiz.ui_sci`) that opens a chromium window
hosting a HUD-style interface inspired by Tony Stark's JARVIS console. Reuses
the same voice / bridge / memory backends as the CustomTkinter UI in
`zasbiz.ui` — both launchers are valid, Sir picks one.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
from datetime import datetime
from pathlib import Path

# UI never makes API calls — Claude Code subprocess does. Stub for config validate.
os.environ.setdefault("ANTHROPIC_API_KEY", "ui-no-key-needed")

# Ensure imports work
_HERE = Path(__file__).resolve().parent.parent.parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from zasbiz.config import CONFIG  # noqa: E402

LOG_DIR = CONFIG.project_root / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(LOG_DIR / "zasbiz_ui_sci.log", encoding="utf-8")],
)
log = logging.getLogger("zasbiz.ui_sci")

WEB_DIR = Path(__file__).resolve().parent / "web"
INDEX_FILE = WEB_DIR / "index.html"


class Api:
    """Bridge exposed to JS as window.pywebview.api.<method>(...)."""

    def __init__(self) -> None:
        self._window = None  # set after create_window
        self._last_reply_at: float = 0.0
        self._stream_handle = None

    def set_window(self, window) -> None:
        self._window = window

    # ---------- exposed to JS ----------
    def get_status(self) -> dict:
        """Live HUD readout for the right sidebar."""
        import psutil

        from zasbiz.scheduler import _read_owner_pid

        try:
            owner_pid = _read_owner_pid()
            daemon_alive = False
            if owner_pid is not None:
                try:
                    daemon_alive = psutil.Process(owner_pid).is_running()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
        except Exception:  # noqa: BLE001
            owner_pid, daemon_alive = None, False

        vm = psutil.virtual_memory()
        du = psutil.disk_usage(str(Path.home().anchor or "/"))

        # Scheduled tasks count
        try:
            from zasbiz.memory import get_memory

            mem = get_memory()
            cur = mem.conn.execute("SELECT COUNT(*) FROM scheduled_tasks WHERE active=1")
            n_tasks = cur.fetchone()[0]
            cur = mem.conn.execute("SELECT COUNT(*) FROM turns")
            n_turns = cur.fetchone()[0]
            cur = mem.conn.execute("SELECT COUNT(*) FROM facts")
            n_facts = cur.fetchone()[0]
        except Exception:  # noqa: BLE001
            n_tasks, n_turns, n_facts = 0, 0, 0

        return {
            "cpu_percent": round(psutil.cpu_percent(interval=None), 1),
            "ram_used_gb": round(vm.used / 1e9, 1),
            "ram_total_gb": round(vm.total / 1e9, 1),
            "ram_percent": vm.percent,
            "disk_percent": du.percent,
            "disk_used_gb": round(du.used / 1e9, 1),
            "disk_total_gb": round(du.total / 1e9, 1),
            "now": datetime.now().strftime("%H:%M:%S"),
            "date": datetime.now().strftime("%a %d %b"),
            "daemon_alive": daemon_alive,
            "daemon_pid": owner_pid,
            "scheduled_tasks": n_tasks,
            "memory_turns": n_turns,
            "memory_facts": n_facts,
            "model": os.environ.get("ZASBIZ_CLAUDE_MODEL", "(default)"),
            "lang": os.environ.get("ZASBIZ_LANG", "en"),
        }

    def send_message(self, text: str) -> dict:
        """Dispatch a chat message — runs in a thread, streams chunks back via JS."""
        import time

        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "empty"}

        log.info("send_message chars=%d", len(text))

        def worker() -> None:
            try:
                from zasbiz.voice.bridge import ask_claude_stream

                def on_chunk(delta: str) -> None:
                    if self._window is not None:
                        # Push delta to JS — JS function appendChunk handles it
                        try:
                            self._window.evaluate_js(
                                f"window.zasbiz.appendChunk({json.dumps(delta)})"
                            )
                        except Exception as e:  # noqa: BLE001
                            log.warning("evaluate_js failed: %s", e)

                use_continue = (time.time() - self._last_reply_at) < 300
                full = ask_claude_stream(
                    text, on_chunk, continue_last=use_continue, timeout_s=180
                )
                self._last_reply_at = time.time()
                if self._window is not None:
                    self._window.evaluate_js(
                        f"window.zasbiz.endReply({json.dumps(full)})"
                    )
            except Exception as e:  # noqa: BLE001
                log.exception("send_message worker failed")
                if self._window is not None:
                    self._window.evaluate_js(
                        f"window.zasbiz.endReply({json.dumps(f'[error] {type(e).__name__}: {e}')})"
                    )

        threading.Thread(target=worker, daemon=True).start()
        return {"ok": True}

    def send_ide_message(self, text: str, active_file: str = "") -> dict:
        """IDE-mode chat: forces Claude (with MCP tools), injects workspace +
        active-file context so 'make a calculator' actually creates files.
        """
        import time

        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "empty"}

        log.info("send_ide_message chars=%d active=%s", len(text), active_file or "(none)")

        def worker() -> None:
            try:
                from zasbiz.voice.bridge import ask_claude_stream

                ctx_lines = [
                    "[Zasbiz IDE context]",
                    f"Workspace root: {CONFIG.project_root}",
                ]
                if active_file:
                    ctx_lines.append(f"Active file in editor: {active_file}")
                ctx_lines.append("")
                ctx_lines.append(
                    "You are pair-programming inside Zasbiz's built-in IDE. You have "
                    "MCP tools available (write_text_file, edit_text_file, "
                    "read_text_file, find_files, run_shell, etc.). When Sir asks for "
                    "something to be built, CREATE the files directly — don't just "
                    "describe how to do it."
                )
                ctx_lines.append("")
                ctx_lines.append("Sir: " + text)
                composite = "\n".join(ctx_lines)

                def on_chunk(delta: str) -> None:
                    if self._window is not None:
                        try:
                            self._window.evaluate_js(
                                f"window.zasbiz.appendChunk({json.dumps(delta)})"
                            )
                        except Exception as e:  # noqa: BLE001
                            log.warning("evaluate_js failed: %s", e)

                use_continue = (time.time() - self._last_reply_at) < 300
                full = ask_claude_stream(
                    composite,
                    on_chunk,
                    continue_last=use_continue,
                    timeout_s=300,
                    force_claude=True,
                )
                self._last_reply_at = time.time()
                if self._window is not None:
                    self._window.evaluate_js(
                        f"window.zasbiz.endReply({json.dumps(full)}); "
                        "if (window.IDE) window.IDE.refreshTree();"
                    )
            except Exception as e:  # noqa: BLE001
                log.exception("send_ide_message worker failed")
                if self._window is not None:
                    self._window.evaluate_js(
                        f"window.zasbiz.endReply({json.dumps(f'[error] {type(e).__name__}: {e}')})"
                    )

        threading.Thread(target=worker, daemon=True).start()
        return {"ok": True}

    def start_voice(self) -> dict:
        """Push-to-talk: record until silence, transcribe, send as message."""
        def worker() -> None:
            try:
                from zasbiz.voice.audio import record_until_silence
                from zasbiz.voice.stt import transcribe

                if self._window is not None:
                    self._window.evaluate_js("window.zasbiz.voiceStarted()")
                audio = record_until_silence(max_seconds=12.0, silence_seconds=1.2)
                if self._window is not None:
                    self._window.evaluate_js("window.zasbiz.voiceTranscribing()")
                result = transcribe(audio)
                text = result.get("text", "").strip()
                if self._window is not None:
                    self._window.evaluate_js(
                        f"window.zasbiz.voiceText({json.dumps(text)})"
                    )
                if text:
                    self.send_message(text)
            except Exception as e:  # noqa: BLE001
                log.exception("voice failed")
                if self._window is not None:
                    self._window.evaluate_js(
                        f"window.zasbiz.voiceFailed({json.dumps(str(e))})"
                    )

        threading.Thread(target=worker, daemon=True).start()
        return {"ok": True}

    def speak(self, text: str) -> dict:
        """Speak `text` via edge-tts (used by JS when a reply completes)."""
        def worker() -> None:
            try:
                from zasbiz.voice.tts import speak

                speak(text)
            except Exception as e:  # noqa: BLE001
                log.warning("speak failed: %s", e)

        threading.Thread(target=worker, daemon=True).start()
        return {"ok": True}

    def set_model(self, model: str) -> dict:
        """Switch the Claude model live. Writes to .env and updates os.environ.

        Accepts: 'opus-4-7' | 'opus-4-6' | 'sonnet-4-6' | 'haiku-4-5' | 'default'
        Maps to the real model IDs.
        """
        MAP = {
            "opus-4-7": "claude-opus-4-7",
            "opus-4-6": "claude-opus-4-6",
            "sonnet-4-6": "claude-sonnet-4-6",
            "haiku-4-5": "claude-haiku-4-5",
            "default": "",
        }
        real = MAP.get(model, model)
        try:
            from dotenv import set_key

            env_path = str(CONFIG.project_root / ".env")
            set_key(env_path, "ZASBIZ_CLAUDE_MODEL", real, quote_mode="never")
            if real:
                os.environ["ZASBIZ_CLAUDE_MODEL"] = real
            else:
                os.environ.pop("ZASBIZ_CLAUDE_MODEL", None)
            log.info("model switched to %r", real or "(default)")
            return {"ok": True, "model": real or "(default)"}
        except Exception as e:  # noqa: BLE001
            log.exception("set_model failed")
            return {"ok": False, "error": str(e)}

    def set_lang(self, lang: str) -> dict:
        """Switch voice language live. en or bn."""
        if lang not in ("en", "bn"):
            return {"ok": False, "error": "unsupported lang"}
        try:
            from dotenv import set_key

            env_path = str(CONFIG.project_root / ".env")
            set_key(env_path, "ZASBIZ_LANG", lang, quote_mode="never")
            os.environ["ZASBIZ_LANG"] = lang
            # Reload voice modules so the new lang picks up
            try:
                import importlib

                import zasbiz.voice.stt as stt_mod
                import zasbiz.voice.tts as tts_mod

                importlib.reload(stt_mod)
                importlib.reload(tts_mod)
            except Exception:  # noqa: BLE001
                pass
            log.info("lang switched to %s", lang)
            return {"ok": True, "lang": lang}
        except Exception as e:  # noqa: BLE001
            log.exception("set_lang failed")
            return {"ok": False, "error": str(e)}

    # ---------- IDE-mode file API ----------
    _IDE_ROOT = CONFIG.project_root
    _IDE_HIDDEN = {
        ".git", ".venv", "__pycache__", "node_modules", ".pytest_cache",
        ".mypy_cache", ".ruff_cache", ".chroma", "dist", "build",
    }
    _IDE_HIDDEN_SUFFIX = (".pyc", ".pyo")
    _IDE_MAX_BYTES = 2_000_000  # 2 MB hard cap on editor reads

    def _ide_resolve(self, rel: str) -> Path | None:
        """Resolve a UI-supplied path inside the workspace; None if outside or invalid."""
        try:
            base = self._IDE_ROOT.resolve()
            target = (base / rel).resolve() if rel else base
            target.relative_to(base)
            return target
        except (ValueError, OSError):
            return None

    def ide_workspace_root(self) -> dict:
        return {"ok": True, "root": str(self._IDE_ROOT), "name": self._IDE_ROOT.name}

    def ide_list_dir(self, rel: str = "") -> dict:
        target = self._ide_resolve(rel)
        if target is None or not target.exists() or not target.is_dir():
            return {"ok": False, "error": "not a directory"}
        entries = []
        try:
            for p in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                if p.name in self._IDE_HIDDEN or p.name.startswith("."):
                    if p.name not in {".env.example", ".gitignore"}:
                        continue
                if p.suffix in self._IDE_HIDDEN_SUFFIX:
                    continue
                entries.append({
                    "name": p.name,
                    "rel": str(p.relative_to(self._IDE_ROOT)).replace("\\", "/"),
                    "dir": p.is_dir(),
                })
        except PermissionError:
            return {"ok": False, "error": "permission denied"}
        return {"ok": True, "entries": entries}

    def ide_read_file(self, rel: str) -> dict:
        target = self._ide_resolve(rel)
        if target is None or not target.exists() or not target.is_file():
            return {"ok": False, "error": "not a file"}
        try:
            if target.stat().st_size > self._IDE_MAX_BYTES:
                return {"ok": False, "error": f"file too large (>{self._IDE_MAX_BYTES} bytes)"}
            try:
                content = target.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                return {"ok": False, "error": "binary file"}
            return {"ok": True, "content": content, "rel": rel}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}

    _IDE_FORBID_DELETE = {".git", ".venv", ".env", ".zasbiz_memory.db", "node_modules"}

    def ide_create_file(self, rel: str) -> dict:
        target = self._ide_resolve(rel)
        if target is None:
            return {"ok": False, "error": "path escapes workspace"}
        if target.exists():
            return {"ok": False, "error": "already exists"}
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch()
            log.info("ide_create_file %s", rel)
            return {"ok": True, "rel": rel}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}

    def ide_create_folder(self, rel: str) -> dict:
        target = self._ide_resolve(rel)
        if target is None:
            return {"ok": False, "error": "path escapes workspace"}
        if target.exists():
            return {"ok": False, "error": "already exists"}
        try:
            target.mkdir(parents=True, exist_ok=False)
            log.info("ide_create_folder %s", rel)
            return {"ok": True, "rel": rel}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}

    def ide_rename(self, rel: str, new_name: str) -> dict:
        target = self._ide_resolve(rel)
        if target is None or not target.exists():
            return {"ok": False, "error": "source not found"}
        new_name = (new_name or "").strip().strip("/\\")
        if not new_name or any(c in new_name for c in '<>:"|?*'):
            return {"ok": False, "error": "invalid name"}
        new_target = target.parent / new_name
        if new_target.exists():
            return {"ok": False, "error": "target exists"}
        try:
            target.rename(new_target)
            new_rel = str(new_target.relative_to(self._IDE_ROOT)).replace("\\", "/")
            log.info("ide_rename %s -> %s", rel, new_rel)
            return {"ok": True, "rel": new_rel}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}

    def ide_delete(self, rel: str) -> dict:
        import shutil

        target = self._ide_resolve(rel)
        if target is None or not target.exists():
            return {"ok": False, "error": "not found"}
        if target == self._IDE_ROOT.resolve():
            return {"ok": False, "error": "refuse to delete workspace root"}
        if target.name in self._IDE_FORBID_DELETE:
            return {"ok": False, "error": f"refuse to delete protected path: {target.name}"}
        # also forbid anything under .git or .venv
        try:
            parts = target.relative_to(self._IDE_ROOT).parts
            if any(p in self._IDE_FORBID_DELETE for p in parts):
                return {"ok": False, "error": "refuse to delete inside protected path"}
        except ValueError:
            return {"ok": False, "error": "outside workspace"}
        try:
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
            log.info("ide_delete %s", rel)
            return {"ok": True}
        except Exception as e:  # noqa: BLE001
            log.exception("ide_delete failed")
            return {"ok": False, "error": str(e)}

    _GREP_SKIP_DIRS = {".git", ".venv", "__pycache__", "node_modules", ".pytest_cache",
                       ".mypy_cache", ".ruff_cache", ".chroma", "dist", "build", ".idea", ".vscode"}
    _GREP_SKIP_EXT = {".pyc", ".pyo", ".so", ".dll", ".exe", ".png", ".jpg", ".jpeg",
                      ".gif", ".bmp", ".ico", ".svg", ".pdf", ".zip", ".gz", ".tar",
                      ".db", ".sqlite", ".bin", ".woff", ".woff2", ".ttf", ".mp3", ".mp4"}
    _GREP_MAX_FILE_BYTES = 1_000_000

    def ide_grep(self, query: str, max_results: int = 300) -> dict:
        """Search files under the workspace for a literal substring.
        Returns up to `max_results` matches as {rel, line, col, preview}.
        """
        import re

        query = (query or "")
        if len(query) < 2:
            return {"ok": False, "error": "query too short"}
        try:
            pattern = re.compile(re.escape(query), re.IGNORECASE)
        except re.error as e:
            return {"ok": False, "error": str(e)}

        results = []
        scanned = 0
        root = self._IDE_ROOT.resolve()
        for path in root.rglob("*"):
            if len(results) >= max_results:
                break
            if scanned > 5000:
                break
            if not path.is_file():
                continue
            # skip noisy paths
            if any(p in self._GREP_SKIP_DIRS for p in path.relative_to(root).parts[:-1]):
                continue
            if path.suffix.lower() in self._GREP_SKIP_EXT:
                continue
            try:
                if path.stat().st_size > self._GREP_MAX_FILE_BYTES:
                    continue
            except OSError:
                continue
            scanned += 1
            try:
                with path.open("r", encoding="utf-8", errors="ignore") as f:
                    for lineno, line in enumerate(f, start=1):
                        m = pattern.search(line)
                        if m:
                            results.append({
                                "rel": str(path.relative_to(root)).replace("\\", "/"),
                                "line": lineno,
                                "col": m.start() + 1,
                                "preview": line.rstrip("\n")[: 200],
                            })
                            if len(results) >= max_results:
                                break
            except Exception:  # noqa: BLE001
                continue
        return {"ok": True, "results": results, "scanned": scanned, "query": query}

    def ide_list_all_files(self, max_files: int = 5000) -> dict:
        """Recursive file list for Ctrl+P fuzzy picker. Honors the same skip rules
        as the grep + tree."""
        root = self._IDE_ROOT.resolve()
        out: list[str] = []
        for path in root.rglob("*"):
            if len(out) >= max_files:
                break
            if not path.is_file():
                continue
            try:
                parts = path.relative_to(root).parts
            except ValueError:
                continue
            if any(p in self._GREP_SKIP_DIRS for p in parts[:-1]):
                continue
            if path.suffix.lower() in self._GREP_SKIP_EXT:
                continue
            out.append("/".join(parts))
        return {"ok": True, "files": out, "truncated": len(out) >= max_files}

    def ide_git_status(self) -> dict:
        """Return a {rel: 'M'|'A'|'D'|'U'|'?'} map for the workspace."""
        import subprocess

        try:
            proc = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=str(self._IDE_ROOT),
                capture_output=True, text=True, timeout=10,
            )
        except FileNotFoundError:
            return {"ok": False, "error": "git not on PATH"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}
        if proc.returncode != 0:
            return {"ok": False, "error": (proc.stderr or "").strip() or "git failed"}
        out: dict[str, str] = {}
        for raw in proc.stdout.splitlines():
            if len(raw) < 4:
                continue
            xy, _, rest = raw[:2], raw[2], raw[3:]
            rel = rest.split(" -> ")[-1].strip().strip('"').replace("\\", "/")
            x, y = xy[0], xy[1]
            if "?" in xy:
                badge = "?"
            elif x in {"D"} or y in {"D"}:
                badge = "D"
            elif x in {"A"} or y in {"A"}:
                badge = "A"
            elif x in {"M", "R", "C", "U"} or y in {"M", "R", "C", "U"}:
                badge = "M"
            else:
                badge = "·"
            out[rel] = badge
        return {"ok": True, "files": out}

    def ide_reveal(self, rel: str) -> dict:
        import subprocess

        target = self._ide_resolve(rel)
        if target is None or not target.exists():
            return {"ok": False, "error": "not found"}
        try:
            # /select highlights the item in Explorer
            subprocess.Popen(["explorer.exe", "/select,", str(target)])
            return {"ok": True}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}

    def ide_write_file(self, rel: str, content: str) -> dict:
        target = self._ide_resolve(rel)
        if target is None:
            return {"ok": False, "error": "path escapes workspace"}
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            log.info("ide_write_file %s (%d bytes)", rel, len(content))
            return {"ok": True, "rel": rel, "bytes": len(content)}
        except Exception as e:  # noqa: BLE001
            log.exception("ide_write_file failed")
            return {"ok": False, "error": str(e)}

    # ---------- Terminal (zasbiz-term extension) ----------
    _term_procs: dict = {}

    def term_run(self, cmd: str, cwd_rel: str = "") -> dict:
        """Run a non-interactive shell command. Streams stdout+stderr to
        window.zasbiz_term.write(exec_id, data); on completion calls .done(exec_id, exit).
        """
        import secrets
        import shlex
        import subprocess
        import threading as _t

        cmd = (cmd or "").strip()
        if not cmd:
            return {"ok": False, "error": "empty command"}

        cwd_path = self._ide_resolve(cwd_rel) if cwd_rel else self._IDE_ROOT
        if cwd_path is None or not cwd_path.exists():
            cwd_path = self._IDE_ROOT
        if not cwd_path.is_dir():
            cwd_path = cwd_path.parent

        exec_id = secrets.token_hex(4)
        log.info("term_run id=%s cwd=%s cmd=%r", exec_id, cwd_path, cmd[:200])

        def worker() -> None:
            # Use PowerShell on Windows so $env: / Get-* / native exes all work
            shell_cmd = ["powershell.exe", "-NoLogo", "-NoProfile", "-Command", cmd]
            try:
                proc = subprocess.Popen(
                    shell_cmd,
                    cwd=str(cwd_path),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    bufsize=1,
                    universal_newlines=True,
                    encoding="utf-8",
                    errors="replace",
                )
            except Exception as e:  # noqa: BLE001
                if self._window is not None:
                    self._window.evaluate_js(
                        f"window.zasbiz_term && window.zasbiz_term.write({json.dumps(exec_id)}, "
                        f"{json.dumps('[spawn failed] ' + str(e))})"
                    )
                    self._window.evaluate_js(
                        f"window.zasbiz_term && window.zasbiz_term.done({json.dumps(exec_id)}, -1)"
                    )
                return

            self._term_procs[exec_id] = proc
            try:
                while True:
                    line = proc.stdout.readline()
                    if not line:
                        break
                    if self._window is not None:
                        try:
                            self._window.evaluate_js(
                                f"window.zasbiz_term && window.zasbiz_term.write("
                                f"{json.dumps(exec_id)}, {json.dumps(line)})"
                            )
                        except Exception:  # noqa: BLE001
                            pass
                proc.wait()
            finally:
                code = proc.returncode if proc.returncode is not None else -1
                self._term_procs.pop(exec_id, None)
                if self._window is not None:
                    try:
                        self._window.evaluate_js(
                            f"window.zasbiz_term && window.zasbiz_term.done("
                            f"{json.dumps(exec_id)}, {code})"
                        )
                    except Exception:  # noqa: BLE001
                        pass

        _t.Thread(target=worker, daemon=True).start()
        return {"ok": True, "exec_id": exec_id, "cwd": str(cwd_path)}

    def term_kill(self, exec_id: str) -> dict:
        proc = self._term_procs.get(exec_id)
        if proc is None:
            return {"ok": False, "error": "no such exec"}
        try:
            proc.terminate()
            return {"ok": True}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}

    # ---------- Extension system ----------
    def ext_list_builtin(self) -> dict:
        """Scan web/extensions/ for manifest.json files and return their metadata."""
        ext_root = WEB_DIR / "extensions"
        out = []
        if ext_root.exists():
            for d in sorted(ext_root.iterdir()):
                if not d.is_dir():
                    continue
                mf = d / "manifest.json"
                if not mf.exists():
                    continue
                try:
                    data = json.loads(mf.read_text(encoding="utf-8"))
                    data["__dir"] = d.name
                    data["__url"] = f"extensions/{d.name}/"
                    out.append(data)
                except Exception as e:  # noqa: BLE001
                    log.warning("bad manifest %s: %s", mf, e)
        return {"ok": True, "extensions": out}

    def toggle_ollama(self, on: bool) -> dict:
        """Enable/disable local Ollama routing for English chat."""
        try:
            from dotenv import set_key

            env_path = str(CONFIG.project_root / ".env")
            set_key(env_path, "ZASBIZ_USE_OLLAMA_ROUTING", "true" if on else "false", quote_mode="never")
            os.environ["ZASBIZ_USE_OLLAMA_ROUTING"] = "true" if on else "false"
            # Reload ollama_bridge so the new flag takes effect this call
            try:
                import importlib

                import zasbiz.voice.ollama_bridge as ob

                importlib.reload(ob)
            except Exception:  # noqa: BLE001
                pass
            log.info("ollama routing %s", "ON" if on else "OFF")
            return {"ok": True, "ollama_routing": on}
        except Exception as e:  # noqa: BLE001
            log.exception("toggle_ollama failed")
            return {"ok": False, "error": str(e)}


def main() -> int:
    import webview

    if not INDEX_FILE.exists():
        log.error("missing %s", INDEX_FILE)
        return 1

    api = Api()
    window = webview.create_window(
        title="Zasbiz · Personal AI",
        url=str(INDEX_FILE),
        js_api=api,
        width=1280,
        height=820,
        min_size=(960, 600),
        background_color="#000510",
        text_select=True,
        confirm_close=False,
    )
    api.set_window(window)
    webview.start(debug=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
