"""Settings dialog for the Zasbiz UI.

Modal CTkToplevel window. Edits get written to .env via python-dotenv so they
persist across launches. Some changes (e.g. ZASBIZ_CLAUDE_MODEL) take effect
on the next claude -p call; others (TTS voice) on the next reply.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

import customtkinter as ctk
from dotenv import dotenv_values, set_key

log = logging.getLogger("zasbiz.ui.settings")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
ENV_PATH = _PROJECT_ROOT / ".env"

# Curated voice list (a subset of edge-tts's catalog covering the locales Sir uses)
TTS_VOICES = [
    "en-GB-RyanNeural",
    "en-GB-SoniaNeural",
    "en-US-GuyNeural",
    "en-US-AriaNeural",
    "bn-BD-PradeepNeural",
    "bn-BD-NabanitaNeural",
    "bn-IN-BashkarNeural",
    "bn-IN-TanishaaNeural",
]

CLAUDE_MODELS = [
    "(default)",
    "claude-haiku-4-5",
    "claude-sonnet-4-6",
    "claude-opus-4-6",
    "claude-opus-4-7",
]

LANGUAGES = ["en", "bn"]


class SettingsDialog(ctk.CTkToplevel):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.title("Zasbiz · Settings")
        self.geometry("560x540")
        self.resizable(False, False)
        self.transient(parent)
        try:
            self.grab_set()
        except Exception:  # noqa: BLE001
            pass

        # Load current values from .env (or os.environ as fallback)
        env = dotenv_values(str(ENV_PATH)) if ENV_PATH.exists() else {}

        def cur(name: str, default: str = "") -> str:
            return env.get(name) or os.environ.get(name) or default

        self.current = {
            "ZASBIZ_USER_NAME": cur("ZASBIZ_USER_NAME", "Sir"),
            "ZASBIZ_LANG": cur("ZASBIZ_LANG", "en"),
            "ZASBIZ_CLAUDE_MODEL": cur("ZASBIZ_CLAUDE_MODEL", ""),
            "ZASBIZ_TTS_VOICE": cur("ZASBIZ_TTS_VOICE", ""),
            "ZASBIZ_HOTKEY": cur("ZASBIZ_HOTKEY", "ctrl+alt+z"),
            "ZASBIZ_WAKE_THRESHOLD": cur("ZASBIZ_WAKE_THRESHOLD", "0.5"),
            "ZASBIZ_WHISPER_DEVICE": cur("ZASBIZ_WHISPER_DEVICE", "cpu"),
        }

        self._vars: dict[str, ctk.StringVar] = {}
        self._build()

    def _build(self) -> None:
        self.grid_columnconfigure(1, weight=1)

        title = ctk.CTkLabel(
            self,
            text="Zasbiz Settings",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color="#7dd3fc",
        )
        title.grid(row=0, column=0, columnspan=2, padx=20, pady=(20, 8), sticky="w")

        subtitle = ctk.CTkLabel(
            self,
            text="Saved to .env — most changes take effect on next reply.",
            font=ctk.CTkFont(size=11),
            text_color="#94a3b8",
        )
        subtitle.grid(row=1, column=0, columnspan=2, padx=20, pady=(0, 16), sticky="w")

        row = 2

        def add_label(text: str, r: int) -> None:
            ctk.CTkLabel(self, text=text, anchor="w", font=ctk.CTkFont(size=12)).grid(
                row=r, column=0, padx=(20, 8), pady=6, sticky="w"
            )

        def add_help(text: str, r: int) -> None:
            ctk.CTkLabel(
                self,
                text=text,
                anchor="w",
                font=ctk.CTkFont(size=10),
                text_color="#64748b",
            ).grid(row=r, column=1, padx=(0, 20), pady=(0, 6), sticky="w")

        # User name
        add_label("Address you as:", row)
        var = ctk.StringVar(value=self.current["ZASBIZ_USER_NAME"])
        self._vars["ZASBIZ_USER_NAME"] = var
        ctk.CTkEntry(self, textvariable=var, width=200).grid(
            row=row, column=1, padx=(0, 20), pady=6, sticky="w"
        )
        row += 1
        add_help("e.g. Sir, boss, your name", row)
        row += 1

        # Language
        add_label("Voice language:", row)
        var = ctk.StringVar(value=self.current["ZASBIZ_LANG"])
        self._vars["ZASBIZ_LANG"] = var
        ctk.CTkSegmentedButton(self, values=LANGUAGES, variable=var, width=160).grid(
            row=row, column=1, padx=(0, 20), pady=6, sticky="w"
        )
        row += 1
        add_help("en = English (Vosk + en-GB voice) · bn = Bengali (Google + bn-BD voice)", row)
        row += 1

        # Claude model
        add_label("Claude model:", row)
        cur_model = self.current["ZASBIZ_CLAUDE_MODEL"] or "(default)"
        var = ctk.StringVar(value=cur_model)
        self._vars["ZASBIZ_CLAUDE_MODEL"] = var
        ctk.CTkOptionMenu(self, values=CLAUDE_MODELS, variable=var, width=200).grid(
            row=row, column=1, padx=(0, 20), pady=6, sticky="w"
        )
        row += 1
        add_help("sonnet-4-6 is the recommended speed/quality balance for chat", row)
        row += 1

        # TTS voice
        add_label("TTS voice:", row)
        cur_voice = self.current["ZASBIZ_TTS_VOICE"] or "(auto by language)"
        var = ctk.StringVar(value=cur_voice)
        self._vars["ZASBIZ_TTS_VOICE"] = var
        ctk.CTkOptionMenu(
            self,
            values=["(auto by language)"] + TTS_VOICES,
            variable=var,
            width=240,
        ).grid(row=row, column=1, padx=(0, 20), pady=6, sticky="w")
        row += 1
        add_help("'(auto)' picks bn-BD-Pradeep for bn, en-GB-Ryan for en", row)
        row += 1

        # Hotkey
        add_label("Voice hotkey:", row)
        var = ctk.StringVar(value=self.current["ZASBIZ_HOTKEY"])
        self._vars["ZASBIZ_HOTKEY"] = var
        ctk.CTkEntry(self, textvariable=var, width=200).grid(
            row=row, column=1, padx=(0, 20), pady=6, sticky="w"
        )
        row += 1
        add_help("e.g. ctrl+alt+z · ctrl+space · F12 · scroll lock", row)
        row += 1

        # Wake threshold
        add_label("Wake threshold:", row)
        var = ctk.StringVar(value=self.current["ZASBIZ_WAKE_THRESHOLD"])
        self._vars["ZASBIZ_WAKE_THRESHOLD"] = var
        ctk.CTkEntry(self, textvariable=var, width=80).grid(
            row=row, column=1, padx=(0, 20), pady=6, sticky="w"
        )
        row += 1
        add_help("0.3 = sensitive · 0.5 = default · 0.7 = strict (fewer false positives)", row)
        row += 1

        # Whisper device
        add_label("Whisper STT device:", row)
        var = ctk.StringVar(value=self.current["ZASBIZ_WHISPER_DEVICE"])
        self._vars["ZASBIZ_WHISPER_DEVICE"] = var
        ctk.CTkSegmentedButton(
            self, values=["cpu", "cuda"], variable=var, width=160
        ).grid(row=row, column=1, padx=(0, 20), pady=6, sticky="w")
        row += 1
        add_help("'cuda' uses your GPU (faster) — needs nvidia-cublas-cu12 installed", row)
        row += 1

        # Buttons
        btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        btn_frame.grid(row=row + 1, column=0, columnspan=2, pady=(20, 16))

        ctk.CTkButton(
            btn_frame, text="Cancel", width=100,
            fg_color="#374151", hover_color="#4b5563",
            command=self.destroy,
        ).grid(row=0, column=0, padx=8)

        ctk.CTkButton(
            btn_frame, text="Save", width=120,
            command=self._on_save,
        ).grid(row=0, column=1, padx=8)

    def _on_save(self) -> None:
        # Ensure .env exists
        if not ENV_PATH.exists():
            ENV_PATH.write_text("# Zasbiz settings\n", encoding="utf-8")

        for key, var in self._vars.items():
            val = var.get().strip()
            # "(default)" / "(auto by language)" map to empty (unset)
            if val.startswith("("):
                val = ""
            try:
                if val:
                    set_key(str(ENV_PATH), key, val, quote_mode="never")
                    os.environ[key] = val
                else:
                    # Clear the key from .env if it was there
                    set_key(str(ENV_PATH), key, "", quote_mode="never")
                    os.environ.pop(key, None)
            except Exception as e:  # noqa: BLE001
                log.warning("could not write %s: %s", key, e)

        log.info("settings saved to .env")
        # Try to reload voice modules so the new TTS voice picks up immediately
        try:
            import importlib

            import zasbiz.voice.tts as tts_mod
            import zasbiz.voice.stt as stt_mod

            importlib.reload(tts_mod)
            importlib.reload(stt_mod)
        except Exception:  # noqa: BLE001
            pass

        self.destroy()
