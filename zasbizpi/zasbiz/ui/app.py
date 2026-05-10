"""Zasbiz desktop chat window.

Reuses the entire existing stack:
  - voice.bridge.ask_claude           — text -> Claude Code (Max plan, free)
  - voice.audio.record_until_silence  — mic capture
  - voice.stt.transcribe              — Vosk (en) / Google (bn)
  - voice.tts.speak                   — edge-tts (Bengali / English)
  - scheduler / memory                — read-only status + delegate writes

All Claude calls happen on background threads so the UI stays responsive.
"""
from __future__ import annotations

import logging
import os
import queue
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable

import customtkinter as ctk

# Ensure imports work when launched standalone via pythonw -m zasbiz.ui
_HERE = Path(__file__).resolve().parent.parent.parent
import sys
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

# The UI never makes API calls; Claude Code subprocess does. Stub so config validates.
os.environ.setdefault("ANTHROPIC_API_KEY", "ui-no-key-needed")

from zasbiz.config import CONFIG  # noqa: E402

log_dir = CONFIG.project_root / "logs"
log_dir.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(log_dir / "zasbiz_ui.log", encoding="utf-8")],
)
log = logging.getLogger("zasbiz.ui")

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

USER_NAME = os.environ.get("ZASBIZ_USER_NAME", "Sir")
LANG = os.environ.get("ZASBIZ_LANG", "en").lower()


class ZasbizApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Zasbiz")
        self.geometry("980x720")
        self.minsize(640, 480)

        self._busy = False
        self._recording = False
        self._language = LANG
        self._tts_enabled = ctk.BooleanVar(value=True)

        self._build_ui()
        self.after(800, self._poll_status)

    # ---------- UI scaffolding ----------
    def _build_ui(self) -> None:
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        # ----- top bar -----
        top = ctk.CTkFrame(self, height=56, corner_radius=0, fg_color=("#1f2933", "#0d1117"))
        top.grid(row=0, column=0, sticky="ew")
        top.grid_columnconfigure(1, weight=1)

        title = ctk.CTkLabel(
            top, text="ZASBIZ", font=ctk.CTkFont(size=20, weight="bold"),
            text_color="#7dd3fc",
        )
        title.grid(row=0, column=0, padx=(20, 8), pady=12, sticky="w")

        subtitle = ctk.CTkLabel(
            top, text=f"  •  {USER_NAME}'s personal AI",
            font=ctk.CTkFont(size=12), text_color="#94a3b8",
        )
        subtitle.grid(row=0, column=1, padx=0, pady=12, sticky="w")

        self.status_dot = ctk.CTkLabel(top, text="●", text_color="#facc15", font=ctk.CTkFont(size=18))
        self.status_dot.grid(row=0, column=2, padx=(0, 4), pady=12, sticky="e")

        self.status_label = ctk.CTkLabel(
            top, text="connecting…", font=ctk.CTkFont(size=12), text_color="#cbd5e1",
        )
        self.status_label.grid(row=0, column=3, padx=(0, 16), pady=12, sticky="e")

        self.lang_button = ctk.CTkSegmentedButton(
            top, values=["en", "bn"], width=110,
            command=self._on_lang_change,
        )
        self.lang_button.set(self._language)
        self.lang_button.grid(row=0, column=4, padx=(0, 12), pady=12, sticky="e")

        ctk.CTkCheckBox(top, text="speak", variable=self._tts_enabled, width=70).grid(
            row=0, column=5, padx=(0, 16), pady=12, sticky="e"
        )

        # ----- chat area -----
        self.chat = ctk.CTkTextbox(
            self, wrap="word", font=ctk.CTkFont(size=14),
            fg_color=("#0f172a", "#0a0f1c"), text_color="#e2e8f0",
            corner_radius=0,
        )
        self.chat.grid(row=1, column=0, sticky="nsew", padx=0, pady=0)
        self.chat.configure(state="disabled")
        # custom tags
        self.chat.tag_config("user", foreground="#7dd3fc")
        self.chat.tag_config("zasbiz", foreground="#fbbf24")
        self.chat.tag_config("system", foreground="#64748b")
        self.chat.tag_config("error", foreground="#f87171")
        self.chat.tag_config("muted", foreground="#475569")

        # ----- bottom: input + send + mic -----
        bottom = ctk.CTkFrame(self, height=80, corner_radius=0, fg_color=("#111827", "#0d1117"))
        bottom.grid(row=2, column=0, sticky="ew")
        bottom.grid_columnconfigure(0, weight=1)

        self.input_box = ctk.CTkTextbox(
            bottom, height=58, wrap="word", font=ctk.CTkFont(size=13),
        )
        self.input_box.grid(row=0, column=0, padx=(16, 6), pady=12, sticky="ew")
        self.input_box.bind("<Return>", self._on_return_key)
        self.input_box.bind("<Shift-Return>", lambda e: None)  # allow newline

        self.mic_button = ctk.CTkButton(
            bottom, text="🎤", width=58, height=58,
            font=ctk.CTkFont(size=24),
            fg_color="#1e293b", hover_color="#334155",
            command=self._on_mic_click,
        )
        self.mic_button.grid(row=0, column=1, padx=(0, 6), pady=12)

        self.send_button = ctk.CTkButton(
            bottom, text="Send", width=80, height=58,
            command=self._on_send_click,
        )
        self.send_button.grid(row=0, column=2, padx=(0, 16), pady=12)

        # greeting
        self._append("Zasbiz", self._greeting(), tag="zasbiz")
        self._append(
            "system",
            "Tip: type below and press Enter, or click the mic for voice. Shift-Enter for newline.",
            tag="muted",
        )

    # ---------- helpers ----------
    def _greeting(self) -> str:
        if self._language == "bn":
            return f"Salam {USER_NAME}, ami Zasbiz. Ki sahajjo korte pari?"
        return f"Online, {USER_NAME}. How may I assist?"

    def _append(self, who: str, text: str, *, tag: str = "system") -> None:
        ts = datetime.now().strftime("%H:%M")
        self.chat.configure(state="normal")
        if tag == "user":
            self.chat.insert("end", f"\n[{ts}] {USER_NAME}\n", "user")
        elif tag == "zasbiz":
            self.chat.insert("end", f"\n[{ts}] Zasbiz\n", "zasbiz")
        elif tag == "error":
            self.chat.insert("end", f"\n[{ts}] error\n", "error")
        else:
            self.chat.insert("end", f"\n[{ts}] {who}\n", "muted")
        self.chat.insert("end", f"{text}\n")
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def _set_busy(self, busy: bool, status: str = "") -> None:
        self._busy = busy
        self.send_button.configure(state="disabled" if busy else "normal")
        if status:
            self.status_label.configure(text=status)

    # ---------- input handlers ----------
    def _on_return_key(self, event):  # noqa: ARG002
        if event.state & 0x0001:  # Shift held
            return None
        self._on_send_click()
        return "break"

    def _on_send_click(self) -> None:
        if self._busy:
            return
        text = self.input_box.get("1.0", "end").strip()
        if not text:
            return
        self.input_box.delete("1.0", "end")
        self._append(USER_NAME, text, tag="user")
        self._set_busy(True, "thinking…")
        threading.Thread(target=self._dispatch_text, args=(text,), daemon=True).start()

    def _dispatch_text(self, text: str) -> None:
        try:
            from zasbiz.voice.bridge import ask_claude

            reply = ask_claude(text, timeout_s=180)
        except Exception as e:  # noqa: BLE001
            log.exception("dispatch failed")
            reply = f"[error] {type(e).__name__}: {e}"

        self.after(0, lambda: self._on_reply(reply))

    def _on_reply(self, reply: str) -> None:
        if reply.startswith("[error]"):
            self._append("error", reply[7:].strip(), tag="error")
        else:
            self._append("Zasbiz", reply, tag="zasbiz")
            if self._tts_enabled.get():
                threading.Thread(target=self._speak, args=(reply,), daemon=True).start()
        self._set_busy(False, "ready")

    def _speak(self, reply: str) -> None:
        try:
            from zasbiz.voice.tts import speak

            speak(reply)
        except Exception as e:  # noqa: BLE001
            log.warning("tts failed: %s", e)

    # ---------- voice ----------
    def _on_mic_click(self) -> None:
        if self._busy or self._recording:
            return
        self._recording = True
        self.mic_button.configure(fg_color="#dc2626", hover_color="#ef4444", text="⏺")
        self._set_busy(True, "listening…")
        threading.Thread(target=self._voice_cycle, daemon=True).start()

    def _voice_cycle(self) -> None:
        try:
            from zasbiz.voice.audio import record_until_silence
            from zasbiz.voice.stt import transcribe

            audio = record_until_silence(max_seconds=12.0, silence_seconds=1.2)
            self.after(0, lambda: self.status_label.configure(text="transcribing…"))
            result = transcribe(audio)
            text = result.get("text", "").strip()
        except Exception as e:  # noqa: BLE001
            log.exception("voice capture failed")
            self.after(0, lambda: self._on_voice_failed(str(e)))
            return

        self.after(0, lambda: self._on_voice_text(text))

    def _on_voice_failed(self, err: str) -> None:
        self.mic_button.configure(fg_color="#1e293b", hover_color="#334155", text="🎤")
        self._recording = False
        self._set_busy(False, "ready")
        self._append("error", f"voice capture failed: {err}", tag="error")

    def _on_voice_text(self, text: str) -> None:
        self.mic_button.configure(fg_color="#1e293b", hover_color="#334155", text="🎤")
        self._recording = False
        if not text:
            self._set_busy(False, "ready")
            self._append("system", "(didn't catch anything)", tag="muted")
            return
        self._append(USER_NAME, text, tag="user")
        self.status_label.configure(text="thinking…")
        threading.Thread(target=self._dispatch_text, args=(text,), daemon=True).start()

    # ---------- language toggle ----------
    def _on_lang_change(self, value: str) -> None:
        self._language = value
        os.environ["ZASBIZ_LANG"] = value
        # Reload stt + tts modules so their cached LANG variables refresh
        import importlib
        try:
            import zasbiz.voice.stt as stt_mod
            import zasbiz.voice.tts as tts_mod
            importlib.reload(stt_mod)
            importlib.reload(tts_mod)
        except Exception as e:  # noqa: BLE001
            log.warning("could not reload voice modules: %s", e)
        self._append("system", f"language set to: {value}", tag="muted")

    # ---------- daemon status polling ----------
    def _poll_status(self) -> None:
        threading.Thread(target=self._read_status, daemon=True).start()
        self.after(8000, self._poll_status)

    def _read_status(self) -> None:
        try:
            from zasbiz.scheduler import _read_owner_pid

            owner_pid = _read_owner_pid()
            if owner_pid is None:
                msg = "no scheduler"
                color = "#facc15"
            else:
                import psutil
                try:
                    p = psutil.Process(owner_pid)
                    if p.is_running():
                        msg = f"daemon pid={owner_pid} active"
                        color = "#34d399"
                    else:
                        msg = "stale lock"
                        color = "#facc15"
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    msg = "stale lock"
                    color = "#facc15"
        except Exception as e:  # noqa: BLE001
            msg = f"err: {type(e).__name__}"
            color = "#f87171"

        self.after(0, lambda: self._set_status(msg, color))

    def _set_status(self, msg: str, color: str) -> None:
        self.status_dot.configure(text_color=color)
        self.status_label.configure(text=msg)


def main() -> int:
    app = ZasbizApp()
    if "--check" in sys.argv:
        # smoke mode: render once, exit cleanly
        app.update_idletasks()
        app.update()
        log.info("UI smoke check OK")
        app.destroy()
        return 0
    app.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
