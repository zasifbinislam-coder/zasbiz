"""Zasbiz desktop chat window.

Reuses the existing Zasbiz stack (voice bridge, voice/audio/STT/TTS, scheduler,
memory) and wraps it in a CustomTkinter chat surface.

Polish in this build:
  - Custom Zasbiz .ico for window + taskbar
  - Markdown-aware chat rendering (bold, italic, code, lists, headings)
  - System tray with right-click menu, minimize-to-tray (close button hides
    the window instead of quitting)
  - Animated mic button while recording (pulse cycle)
  - Per-thread ANTHROPIC_API_KEY stripping when subprocess-spawning claude
    (handled by voice.bridge already)
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import customtkinter as ctk

# Ensure imports work when launched via pythonw -m zasbiz.ui from anywhere
_HERE = Path(__file__).resolve().parent.parent.parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

# UI never makes API calls — Claude Code subprocess does. Stub for config validate.
os.environ.setdefault("ANTHROPIC_API_KEY", "ui-no-key-needed")

from zasbiz.config import CONFIG  # noqa: E402
from zasbiz.ui.markdown_render import render as md_render  # noqa: E402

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
ICON_PATH = Path(__file__).resolve().parent / "zasbiz.ico"
LOCK_PATH = CONFIG.project_root / ".ui.pid"


def _existing_ui_alive() -> int | None:
    """If another zasbiz.ui process is already running, return its pid; else None."""
    try:
        pid = int(LOCK_PATH.read_text().strip())
    except (FileNotFoundError, ValueError, OSError):
        return None
    if pid == os.getpid():
        return None
    try:
        import psutil

        p = psutil.Process(pid)
        if p.is_running() and p.status() != psutil.STATUS_ZOMBIE:
            # Confirm it's actually a zasbiz.ui (not some random reused pid)
            try:
                cmd = " ".join(p.cmdline()).lower()
                if "zasbiz.ui" in cmd:
                    return pid
            except Exception:  # noqa: BLE001
                return pid  # be conservative — assume same kind
    except Exception:  # noqa: BLE001
        pass
    return None


def _take_ui_lock() -> bool:
    try:
        LOCK_PATH.write_text(str(os.getpid()))
        return True
    except OSError as e:
        log.warning("could not write UI lock %s: %s", LOCK_PATH, e)
        return False


def _release_ui_lock() -> None:
    try:
        if LOCK_PATH.exists() and LOCK_PATH.read_text().strip() == str(os.getpid()):
            LOCK_PATH.unlink()
    except OSError:
        pass


class ZasbizApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Zasbiz")
        self.geometry("980x720")
        self.minsize(640, 480)

        # Window icon
        if ICON_PATH.exists():
            try:
                self.iconbitmap(default=str(ICON_PATH))
            except Exception as e:  # noqa: BLE001
                log.warning("could not set iconbitmap: %s", e)

        self._busy = False
        self._recording = False
        self._mic_pulse_phase = 0
        self._language = LANG
        self._tts_enabled = ctk.BooleanVar(value=True)
        self._tray_icon = None
        self._tray_thread: threading.Thread | None = None
        self._stream_handle = None  # filled while a streamed reply is in flight
        self._last_user_text: str | None = None
        self._last_reply_at: float = 0.0  # for --continue follow-up window
        self._stream_buffer: list[str] = []  # accumulated chunks for current stream
        self._streaming_tts = None  # zasbiz.voice.streaming_tts.StreamingTts | None

        # Gemini-style conversation mode: after Zasbiz speaks, auto-listen again
        # until the user stays silent for `_max_silent_turns` consecutive listens.
        self._in_conversation = False
        self._silent_streak = 0
        self._max_silent_turns = 2  # ~16-24s of silence before exit

        self._last_rate_limit_warning_at: float = 0.0
        self._build_ui()
        self._build_chat_tags()
        self._setup_tray()

        # Hide-on-close instead of quit (stays alive in tray)
        self.protocol("WM_DELETE_WINDOW", self._on_window_close)
        self.bind("<Unmap>", self._on_minimize)

        self.after(800, self._poll_status)

    # ---------- chat tag styling ----------
    def _build_chat_tags(self) -> None:
        c = self.chat
        c.tag_config("user", foreground="#7dd3fc", spacing1=6, spacing3=2)
        c.tag_config("zasbiz", foreground="#fbbf24", spacing1=6, spacing3=2)
        c.tag_config("system", foreground="#64748b", spacing1=4)
        c.tag_config("error", foreground="#f87171", spacing1=4)
        c.tag_config("muted", foreground="#475569")

        # Markdown tags
        c.tag_config("bold", foreground="#f1f5f9")  # CTkTextbox underlying tk Text doesn't support font-weight per-tag easily; bright color stands in
        c.tag_config("italic", foreground="#cbd5e1")
        c.tag_config("code_inline", foreground="#bef264", background="#1e293b")
        c.tag_config("code_block", foreground="#bef264", background="#0b1220",
                     lmargin1=20, lmargin2=20, spacing1=4, spacing3=4)
        c.tag_config("code_block_label", foreground="#94a3b8")
        c.tag_config("h1", foreground="#7dd3fc", spacing1=10, spacing3=4)
        c.tag_config("h2", foreground="#7dd3fc", spacing1=8, spacing3=2)
        c.tag_config("h3", foreground="#7dd3fc", spacing1=6, spacing3=2)
        c.tag_config("bullet", foreground="#cbd5e1")

    # ---------- UI scaffolding ----------
    def _build_ui(self) -> None:
        self.grid_rowconfigure(2, weight=1)  # chat row stretches
        self.grid_columnconfigure(0, weight=1)

        # ----- big hero header (animated orb + greeting) -----
        hero = ctk.CTkFrame(self, height=140, corner_radius=0, fg_color=("#0a0f1c", "#0a0f1c"))
        hero.grid(row=0, column=0, sticky="ew")
        hero.grid_columnconfigure(1, weight=1)

        # The orb
        from zasbiz.ui.orb import ZasbizOrb

        self.orb = ZasbizOrb(hero, size=110, bg="#0a0f1c")
        self.orb.grid(row=0, column=0, rowspan=2, padx=(28, 18), pady=12)

        ctk.CTkLabel(
            hero, text="ZASBIZ", font=ctk.CTkFont(size=28, weight="bold"),
            text_color="#7dd3fc",
        ).grid(row=0, column=1, padx=0, pady=(20, 0), sticky="sw")

        ctk.CTkLabel(
            hero, text=f"{USER_NAME}'s personal AI  ·  always here",
            font=ctk.CTkFont(size=13), text_color="#64748b",
        ).grid(row=1, column=1, padx=0, pady=(0, 20), sticky="nw")

        # ----- top bar (status / lang / speak / settings) -----
        top = ctk.CTkFrame(self, height=44, corner_radius=0, fg_color=("#0d1117", "#0d1117"))
        top.grid(row=1, column=0, sticky="ew")
        top.grid_columnconfigure(0, weight=1)

        self.status_dot = ctk.CTkLabel(top, text="●", text_color="#facc15", font=ctk.CTkFont(size=16))
        self.status_dot.grid(row=0, column=1, padx=(0, 4), pady=10, sticky="e")

        self.status_label = ctk.CTkLabel(
            top, text="connecting…", font=ctk.CTkFont(size=11), text_color="#94a3b8",
        )
        self.status_label.grid(row=0, column=2, padx=(0, 16), pady=10, sticky="e")

        self.lang_button = ctk.CTkSegmentedButton(
            top, values=["en", "bn"], width=100, height=26,
            command=self._on_lang_change,
        )
        self.lang_button.set(self._language)
        self.lang_button.grid(row=0, column=3, padx=(0, 10), pady=10, sticky="e")

        ctk.CTkCheckBox(top, text="speak", variable=self._tts_enabled, width=66).grid(
            row=0, column=4, padx=(0, 8), pady=10, sticky="e"
        )

        ctk.CTkButton(
            top, text="⚙", width=40, height=32,
            fg_color="#1e293b", hover_color="#334155",
            font=ctk.CTkFont(size=16),
            corner_radius=8,
            command=self._open_settings,
        ).grid(row=0, column=5, padx=(0, 16), pady=8, sticky="e")

        # ----- chat area -----
        self.chat = ctk.CTkTextbox(
            self, wrap="word", font=ctk.CTkFont(size=14),
            fg_color=("#0f172a", "#0a0f1c"), text_color="#e2e8f0",
            corner_radius=0,
        )
        self.chat.grid(row=2, column=0, sticky="nsew", padx=0, pady=0)
        self.chat.configure(state="disabled")

        # ----- quick-action chips (Bengali suggestions, one click sends) -----
        chips = ctk.CTkFrame(self, height=40, corner_radius=0, fg_color=("#0a0f1c", "#0a0f1c"))
        chips.grid(row=3, column=0, sticky="ew")
        # Chip labels are Banglish (easy for Sir to read at a glance), but the
        # prompts sent are Bengali Unicode so they bypass the local-LLM router
        # and go to Claude where Bengali quality is good.
        chip_specs = [
            ("⏰ Akhon koyta baje", "এখন কয়টা বাজে?"),
            ("📊 System status", "আমার সিস্টেম স্ট্যাটাস কী?"),
            ("🌤 Weather", "আজকে ঢাকার আবহাওয়া কেমন?"),
            ("📋 Today's reminders", "আজকে আমার কি কি reminder আছে?"),
            ("🎵 Play song", "একটা বাংলা গান চালাও"),
        ]
        for i, (label, prompt) in enumerate(chip_specs):
            ctk.CTkButton(
                chips, text=label, height=28,
                font=ctk.CTkFont(size=11),
                fg_color="#1e293b", hover_color="#334155",
                text_color="#cbd5e1", corner_radius=14,
                command=lambda p=prompt: self._send_quick(p),
            ).grid(row=0, column=i, padx=(16 if i == 0 else 6, 6), pady=6, sticky="w")

        # ----- bottom: input + send + mic -----
        bottom = ctk.CTkFrame(self, height=80, corner_radius=0, fg_color=("#111827", "#0d1117"))
        bottom.grid(row=4, column=0, sticky="ew")
        bottom.grid_columnconfigure(0, weight=1)

        self.input_box = ctk.CTkTextbox(
            bottom, height=58, wrap="word", font=ctk.CTkFont(size=13),
        )
        self.input_box.grid(row=0, column=0, padx=(16, 6), pady=12, sticky="ew")
        self.input_box.bind("<Return>", self._on_return_key)
        self.input_box.bind("<Shift-Return>", lambda e: None)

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

        # Stop button — same slot as Send. Hidden by default; shown while a stream is in flight.
        self.stop_button = ctk.CTkButton(
            bottom, text="Stop", width=80, height=58,
            fg_color="#7f1d1d", hover_color="#dc2626",
            command=self._on_stop_click,
        )

        # Greeting
        self._append_role("Zasbiz", "zasbiz")
        self._append_markdown(self._greeting())
        self._append_role("system", "muted")
        self._append_plain(
            "Tip: type below and Enter, or click 🎤 for voice. "
            "Close button minimizes to tray — right-click tray icon to quit.\n"
        )

    # ---------- helpers ----------
    def _greeting(self) -> str:
        if self._language == "bn":
            return f"Salam {USER_NAME}, ami Zasbiz. **Ki sahajjo korte pari?**"
        return f"Online, {USER_NAME}. How may I assist?"

    def _append_role(self, who: str, tag: str) -> None:
        ts = datetime.now().strftime("%H:%M")
        self.chat.configure(state="normal")
        self.chat.insert("end", f"\n[{ts}] {who}\n", tag)
        self.chat.configure(state="disabled")

    def _append_plain(self, text: str) -> None:
        self.chat.configure(state="normal")
        self.chat.insert("end", text)
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def _append_markdown(self, md: str) -> None:
        self.chat.configure(state="normal")
        for segment, tag in md_render(md):
            if tag is None:
                self.chat.insert("end", segment)
            else:
                self.chat.insert("end", segment, tag)
        self.chat.insert("end", "\n")
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def _set_busy(self, busy: bool, status: str = "") -> None:
        self._busy = busy
        self.send_button.configure(state="disabled" if busy else "normal")
        if status:
            self.status_label.configure(text=status)
        # Drive the orb based on app state
        if hasattr(self, "orb"):
            if self._recording:
                self.orb.set_state("listening")
            elif busy:
                # Streaming reply in progress — speaking if TTS active else thinking
                if self._streaming_tts is not None and not getattr(
                    self._streaming_tts, "is_finished", True
                ):
                    self.orb.set_state("speaking")
                else:
                    self.orb.set_state("thinking")
            else:
                self.orb.set_state("idle")

    def _send_quick(self, prompt: str) -> None:
        """Quick-action chip click: drop prompt into input and send immediately."""
        if self._busy:
            return
        self.input_box.delete("1.0", "end")
        self.input_box.insert("1.0", prompt)
        self._on_send_click()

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
        self._last_user_text = text
        self._append_role(USER_NAME, "user")
        self._append_plain(text + "\n")
        self._set_busy(True, "streaming…")
        self._show_stop_button()
        # Start a streaming reply: each chunk appears live in the chat.
        threading.Thread(target=self._dispatch_text_stream, args=(text,), daemon=True).start()

    # ---------- streaming reply path ----------
    def _should_continue_session(self) -> bool:
        """Pass --continue if the previous reply ended within the last 5 minutes."""
        if not self._last_reply_at:
            return False
        return (time.time() - self._last_reply_at) < 300  # 5 min window

    def _begin_streaming_reply(self) -> None:
        self._stream_buffer = []
        self._append_role("Zasbiz", "zasbiz")
        # Spin up sentence-streaming TTS so audio starts before the full reply finishes
        self._streaming_tts = None
        if self._tts_enabled.get():
            try:
                from zasbiz.voice.streaming_tts import StreamingTts

                self._streaming_tts = StreamingTts()
            except Exception as e:  # noqa: BLE001
                log.warning("streaming TTS unavailable: %s", e)

    def _append_streaming_chunk(self, delta: str) -> None:
        self._stream_buffer.append(delta)
        self.chat.configure(state="normal")
        self.chat.insert("end", delta)
        self.chat.see("end")
        self.chat.configure(state="disabled")
        # Feed the same chunk to TTS — it'll buffer until a full sentence is ready
        if self._streaming_tts is not None:
            try:
                self._streaming_tts.feed(delta)
            except Exception as e:  # noqa: BLE001
                log.warning("streaming TTS feed failed: %s", e)

    def _end_streaming_reply(self, full: str) -> None:
        # Snap-to-markdown: delete the raw streamed text and re-insert with markdown tags
        # so the final reply renders bold/italic/code/headings/lists properly.
        clean = full.strip()
        is_displayable = (
            clean
            and not clean.startswith("[error]")
            and not clean.startswith("Claude Code exited")
            and clean != "[cancelled]"
        )
        if is_displayable:
            try:
                self.chat.configure(state="normal")
                # The streamed text started right after the "[hh:mm] Zasbiz\n" header.
                # We walk back streamed_len chars from end-1c and re-render that span
                # through the markdown formatter so bold/italic/code/lists render properly.
                streamed_len = sum(len(c) for c in self._stream_buffer)
                start_offset = streamed_len
                start_idx = self.chat.index(f"end-1c -{start_offset}c")
                self.chat.delete(start_idx, "end-1c")
                # Re-insert with markdown tags
                from zasbiz.ui.markdown_render import render as md_render

                for segment, tag in md_render(clean):
                    if tag is None:
                        self.chat.insert("end", segment)
                    else:
                        self.chat.insert("end", segment, tag)
                self.chat.insert("end", "\n")
                self.chat.see("end")
                self.chat.configure(state="disabled")
            except Exception as e:  # noqa: BLE001
                # Re-render failed; fall back to just appending a newline
                log.warning("markdown snap-render failed: %s", e)
                self.chat.configure(state="normal")
                self.chat.insert("end", "\n")
                self.chat.configure(state="disabled")
        else:
            self.chat.configure(state="normal")
            self.chat.insert("end", "\n")
            self.chat.configure(state="disabled")
        if clean.startswith("[error]") or clean.startswith("Claude Code exited"):
            log.warning("stream ended in error: %s", clean[:200])
            if self._streaming_tts is not None:
                self._streaming_tts.cancel()
        elif clean == "[cancelled]":
            self._append_role("system", "muted")
            self._append_plain("(stopped)\n")
            if self._streaming_tts is not None:
                self._streaming_tts.cancel()
        else:
            # Normal completion — let the streaming TTS drain its remaining buffer
            if self._streaming_tts is not None:
                try:
                    self._streaming_tts.end()
                except Exception as e:  # noqa: BLE001
                    log.warning("streaming TTS end failed: %s", e)

        # If we were streaming TTS, hold its reference so we can wait for it to drain
        finished_tts = self._streaming_tts
        self._streaming_tts = None
        self._stream_handle = None
        self._last_reply_at = time.time()
        self._hide_stop_button()
        self._set_busy(False, "ready")

        # Conversation mode: after Zasbiz finishes speaking, re-open the mic.
        # We must wait for audio playback to fully drain — otherwise the mic
        # captures Zasbiz's own voice as the user's next input.
        if (
            self._in_conversation
            and not clean.startswith("[error]")
            and not clean.startswith("Claude Code exited")
            and clean != "[cancelled]"
        ):
            self._wait_for_tts_then_listen(finished_tts)
        else:
            # Exit conversation on errors / cancellations / Claude failure
            if self._in_conversation:
                self._exit_conversation()

    def _wait_for_tts_then_listen(self, tts) -> None:
        """Poll until streaming TTS is fully finished, then re-open the mic."""
        if tts is not None and not tts.is_finished:
            self.after(250, lambda: self._wait_for_tts_then_listen(tts))
            return
        if not self._in_conversation:
            return
        # Small grace so the audio device fully releases before we re-record
        self.after(400, self._start_listen_cycle)

    def _dispatch_text_stream(self, text: str) -> None:
        from zasbiz.voice.bridge import ask_claude_stream

        # UI-thread setup: show "Zasbiz" header before the first chunk
        self.after(0, self._begin_streaming_reply)

        def on_chunk(delta: str) -> None:
            # Marshal back onto Tk thread for safe widget mutation
            self.after(0, lambda d=delta: self._append_streaming_chunk(d))

        def handle_sink(handle) -> None:
            self._stream_handle = handle

        try:
            full = ask_claude_stream(
                text,
                on_chunk,
                continue_last=self._should_continue_session(),
                timeout_s=240,
                handle_sink=handle_sink,
            )
        except Exception as e:  # noqa: BLE001
            log.exception("stream failed")
            full = f"[error] {type(e).__name__}: {e}"
            self.after(0, lambda d=full: self._append_streaming_chunk(d))

        self.after(0, lambda f=full: self._end_streaming_reply(f))

    def _on_stop_click(self) -> None:
        h = self._stream_handle
        if h is not None:
            log.info("user clicked Stop — cancelling stream")
            h.cancel()
        if self._streaming_tts is not None:
            try:
                self._streaming_tts.cancel()
            except Exception:  # noqa: BLE001
                pass
        # Stop also exits conversation mode — Sir explicitly asked to halt
        if self._in_conversation:
            self._exit_conversation("(conversation ended)")
        self._hide_stop_button()

    def _show_stop_button(self) -> None:
        self.send_button.grid_remove()
        self.stop_button.grid(row=0, column=2, padx=(0, 16), pady=12)

    def _hide_stop_button(self) -> None:
        self.stop_button.grid_remove()
        self.send_button.grid(row=0, column=2, padx=(0, 16), pady=12)

    @staticmethod
    def _strip_markdown(md: str) -> str:
        import re

        # remove fences entirely (code blocks aren't speakable)
        md = re.sub(r"```.*?```", " (code block) ", md, flags=re.DOTALL)
        # remove inline code backticks
        md = re.sub(r"`([^`]+)`", r"\1", md)
        # bold/italic markers
        md = re.sub(r"\*\*(.+?)\*\*", r"\1", md)
        md = re.sub(r"\*(.+?)\*", r"\1", md)
        md = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"\1", md)
        # heading markers
        md = re.sub(r"^#{1,3}\s+", "", md, flags=re.MULTILINE)
        return md.strip()

    def _speak(self, reply: str) -> None:
        try:
            from zasbiz.voice.tts import speak

            speak(reply)
        except Exception as e:  # noqa: BLE001
            log.warning("tts failed: %s", e)

    # ---------- voice ----------
    def _on_mic_click(self) -> None:
        # If we're already in conversation mode, mic-click acts as Stop
        if self._in_conversation and self._recording:
            self._exit_conversation("(conversation ended by you)")
            self._set_busy(False, "ready")
            return
        if self._busy or self._recording:
            return
        # Entering Gemini-style conversation: first listen is just like before,
        # but after Zasbiz finishes speaking we'll auto-listen again.
        self._in_conversation = True
        self._silent_streak = 0
        self._start_listen_cycle()

    def _start_listen_cycle(self) -> None:
        """Open the mic and listen for one user utterance."""
        if self._recording:
            return
        self._recording = True
        self._mic_pulse_phase = 0
        self._animate_mic()
        status = "listening… (conversation)" if self._in_conversation else "listening…"
        self._set_busy(True, status)
        threading.Thread(target=self._voice_cycle, daemon=True).start()

    def _exit_conversation(self, reason: str | None = None) -> None:
        was_in = self._in_conversation
        self._in_conversation = False
        self._silent_streak = 0
        self._recording = False
        self.mic_button.configure(fg_color="#1e293b", hover_color="#334155", text="🎤")
        if was_in and reason:
            self._append_role("system", "muted")
            self._append_plain(reason + "\n")

    def _animate_mic(self) -> None:
        """Pulse the mic button cyan↔red while recording."""
        if not self._recording:
            self.mic_button.configure(fg_color="#1e293b", hover_color="#334155", text="🎤")
            return
        # 3-frame pulse: red, dark red, bright red, repeating
        colors = ["#dc2626", "#7f1d1d", "#ef4444"]
        symbols = ["⏺", "⏺", "⏺"]
        c = colors[self._mic_pulse_phase % len(colors)]
        s = symbols[self._mic_pulse_phase % len(symbols)]
        self.mic_button.configure(fg_color=c, hover_color="#ef4444", text=s)
        self._mic_pulse_phase += 1
        self.after(280, self._animate_mic)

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
        self._recording = False
        self._set_busy(False, "ready")
        self._append_role("error", "error")
        self._append_plain(f"voice capture failed: {err}\n")

    def _on_voice_text(self, text: str) -> None:
        self._recording = False
        if not text:
            # No speech captured. In conversation mode, give one more chance.
            if self._in_conversation:
                self._silent_streak += 1
                if self._silent_streak < self._max_silent_turns:
                    self._append_role("system", "muted")
                    self._append_plain(
                        f"(silence — listening again, {self._max_silent_turns - self._silent_streak} more chance)\n"
                    )
                    self.after(400, self._start_listen_cycle)
                    return
                # Two silent cycles in a row → end conversation
                self._exit_conversation("(conversation ended — say something to start again)")
                self._set_busy(False, "ready")
                return
            self._set_busy(False, "ready")
            self._append_role("system", "muted")
            self._append_plain("(didn't catch anything)\n")
            return

        # Got speech — reset silence counter, dispatch
        self._silent_streak = 0
        self._last_user_text = text
        self._append_role(USER_NAME, "user")
        self._append_plain(text + "\n")
        self.status_label.configure(text="streaming…")
        self._show_stop_button()
        threading.Thread(target=self._dispatch_text_stream, args=(text,), daemon=True).start()

    # ---------- language toggle ----------
    def _on_lang_change(self, value: str) -> None:
        self._language = value
        os.environ["ZASBIZ_LANG"] = value
        import importlib

        try:
            import zasbiz.voice.stt as stt_mod
            import zasbiz.voice.tts as tts_mod

            importlib.reload(stt_mod)
            importlib.reload(tts_mod)
        except Exception as e:  # noqa: BLE001
            log.warning("could not reload voice modules: %s", e)
        self._append_role("system", "muted")
        self._append_plain(f"language set to: {value}\n")

    # ---------- system tray ----------
    def _setup_tray(self) -> None:
        try:
            import pystray
            from PIL import Image
        except ImportError as e:
            log.warning("pystray unavailable, no system tray: %s", e)
            return

        if not ICON_PATH.exists():
            log.warning("zasbiz.ico missing, no tray icon")
            return

        try:
            tray_image = Image.open(str(ICON_PATH))
        except Exception as e:  # noqa: BLE001
            log.warning("could not load tray icon: %s", e)
            return

        menu = pystray.Menu(
            pystray.MenuItem("Open Zasbiz", self._tray_show, default=True),
            pystray.MenuItem("Hide", self._tray_hide),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._tray_quit),
        )
        self._tray_icon = pystray.Icon(
            "zasbiz",
            tray_image,
            f"Zasbiz — {USER_NAME}'s AI",
            menu,
        )
        self._tray_thread = threading.Thread(target=self._tray_icon.run, daemon=True)
        self._tray_thread.start()
        log.info("system tray icon started")

    def _tray_show(self, _icon=None, _item=None) -> None:
        self.after(0, self._show_window)

    def _tray_hide(self, _icon=None, _item=None) -> None:
        self.after(0, self.withdraw)

    def _tray_quit(self, _icon=None, _item=None) -> None:
        log.info("quitting via tray menu")
        if self._tray_icon is not None:
            try:
                self._tray_icon.stop()
            except Exception:  # noqa: BLE001
                pass
        self.after(0, self._real_quit)

    def _show_window(self) -> None:
        self.deiconify()
        self.lift()
        self.focus_force()

    def _on_window_close(self) -> None:
        # Hide instead of quit so tray icon stays
        log.info("window close pressed — minimizing to tray")
        self.withdraw()

    def _on_minimize(self, _event=None) -> None:
        # Optional: also hide on system minimize. Disabled — feels too aggressive.
        pass

    def _real_quit(self) -> None:
        _release_ui_lock()
        try:
            self.destroy()
        except Exception:  # noqa: BLE001
            pass
        os._exit(0)

    # ---------- settings ----------
    def _open_settings(self) -> None:
        try:
            from zasbiz.ui.settings_dialog import SettingsDialog

            SettingsDialog(self)
        except Exception as e:  # noqa: BLE001
            log.exception("could not open settings dialog")
            self._append_role("error", "error")
            self._append_plain(f"settings failed: {type(e).__name__}: {e}\n")

    # ---------- daemon status polling ----------
    def _poll_status(self) -> None:
        threading.Thread(target=self._read_status, daemon=True).start()
        self.after(8000, self._poll_status)

    def _read_status(self) -> None:
        # Rate-limit takes priority — surface immediately if we just hit one
        try:
            from zasbiz.voice.bridge import get_last_rate_limit

            rl, seen_at = get_last_rate_limit()
            if rl and seen_at > self._last_rate_limit_warning_at:
                # Surface if rate limit is hit, regardless of which field signals it.
                # Claude Code emits at least three variants we've seen in the wild:
                #   status=allowed, overage_status=rejected   → about to hit
                #   status=limited                            → window exhausted
                #   status=rejected                           → hard reject mid-stream
                if (
                    rl.get("status") in ("limited", "rejected")
                    or rl.get("overage_status") == "rejected"
                ):
                    resets_at = rl.get("resets_at")
                    when = ""
                    if resets_at:
                        from datetime import datetime

                        try:
                            when = " · resets at " + datetime.fromtimestamp(
                                float(resets_at)
                            ).strftime("%H:%M")
                        except (ValueError, OSError):
                            when = ""
                    self._last_rate_limit_warning_at = seen_at
                    self.after(
                        0,
                        lambda: self._set_status(
                            f"⚠ Max plan rate window hit{when}", "#f87171"
                        ),
                    )
                    return
        except Exception:  # noqa: BLE001
            pass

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


def _force_kill_existing(pid: int) -> bool:
    """Hard-kill a hung zasbiz.ui process so a fresh launch can take the lock."""
    try:
        import psutil

        p = psutil.Process(pid)
        log.info("--force: killing existing pid=%d (%s)", pid, p.name())
        p.terminate()
        try:
            p.wait(timeout=3)
        except psutil.TimeoutExpired:
            p.kill()
            p.wait(timeout=3)
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("could not kill pid=%d: %s", pid, e)
        return False


def main() -> int:
    force = "--force" in sys.argv
    # Single-instance check — refuse to launch a second copy
    if "--check" not in sys.argv:
        existing = _existing_ui_alive()
        if existing is not None:
            if force:
                if _force_kill_existing(existing):
                    # Wait briefly for lock release
                    import time as _t

                    _t.sleep(0.5)
                else:
                    log.warning("--force given but could not terminate pid=%d", existing)
                    return 1
            else:
                log.info("another zasbiz.ui is already running pid=%d — exiting", existing)
                try:
                    from zasbiz.notifications import notify

                    notify(
                        "Zasbiz already running",
                        f"Existing window (pid {existing}) is in the system tray. "
                        "Right-click tray → Open, or relaunch with --force to take over.",
                    )
                except Exception:  # noqa: BLE001
                    pass
                return 0
        _take_ui_lock()

    app = ZasbizApp()
    if "--check" in sys.argv:
        app.update_idletasks()
        app.update()
        log.info("UI smoke check OK")
        if app._tray_icon is not None:
            try:
                app._tray_icon.stop()
            except Exception:  # noqa: BLE001
                pass
        app.destroy()
        return 0
    try:
        app.mainloop()
    finally:
        _release_ui_lock()
    return 0


if __name__ == "__main__":
    sys.exit(main())
