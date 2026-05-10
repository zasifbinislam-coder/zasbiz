"""Porcupine-based custom wake word for Zasbiz.

Picovoice Porcupine is the practical path to a real "Zasbiz" wake word.
The pre-trained openWakeWord models we tried (hey_jarvis etc.) didn't fire
for Sir's accent + Bluetooth headset audio compression — Porcupine is far
more robust and lets you generate a custom "Zasbiz" .ppn keyword file for
free at https://console.picovoice.ai/.

Setup, ~5 minutes:
  1. Sign up at https://console.picovoice.ai/  (free, GitHub login is fine)
  2. Copy your AccessKey from the dashboard
  3. Generate a wake word:
     - Wake Word Engine → Create Wake Word
     - Phrase: "Zasbiz"  (or "Hey Zasbiz")
     - Platform: Windows (or Linux for the Pi)
     - Download the .ppn file
  4. Drop the .ppn into:  zasbiz/voice/wake_models/Zasbiz_windows.ppn
  5. Add to your .env:
       PORCUPINE_ACCESS_KEY=<your access key>
       ZASBIZ_PPN_PATH=zasbiz/voice/wake_models/Zasbiz_windows.ppn
  6. pip install pvporcupine
  7. Run:  python -m zasbiz.voice --use-wake-word

Free-tier limits (2026): 3 active users per access key, 30 days renewable
trial that just needs you to log in to extend. Plenty for personal use.

This module is import-safe even when pvporcupine isn't installed — it'll
just refuse to construct the detector and tell you what to do.
"""
from __future__ import annotations

import logging
import os
import struct
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np

log = logging.getLogger("zasbiz.voice.wake_porcupine")


def is_available() -> bool:
    """True if pvporcupine is importable AND access key + .ppn are configured."""
    try:
        import pvporcupine  # noqa: F401
    except ImportError:
        return False
    return bool(
        os.environ.get("PORCUPINE_ACCESS_KEY")
        and os.environ.get("ZASBIZ_PPN_PATH")
    )


class PorcupineDetector:
    """Drop-in replacement for the openWakeWord WakeDetector.

    Same interface (.feed(frame) -> bool, .listen_for_wake(frames)), so
    voice/daemon.py can swap implementations based on availability.
    """

    def __init__(self, *, sensitivity: float | None = None) -> None:
        try:
            import pvporcupine
        except ImportError as e:
            raise RuntimeError(
                "pvporcupine not installed. Run: pip install pvporcupine"
            ) from e

        access_key = os.environ.get("PORCUPINE_ACCESS_KEY")
        if not access_key:
            raise RuntimeError(
                "PORCUPINE_ACCESS_KEY missing. Get one free at "
                "https://console.picovoice.ai/ and add it to .env"
            )

        ppn_path_str = os.environ.get("ZASBIZ_PPN_PATH")
        if not ppn_path_str:
            raise RuntimeError(
                "ZASBIZ_PPN_PATH missing. Generate a 'Zasbiz' wake word at "
                "https://console.picovoice.ai/ and point this at the .ppn file."
            )

        ppn_path = Path(ppn_path_str)
        if not ppn_path.is_absolute():
            # Resolve relative to project root
            ppn_path = Path(__file__).resolve().parent.parent.parent / ppn_path
        if not ppn_path.exists():
            raise RuntimeError(f"PPN file not found: {ppn_path}")

        sens = sensitivity if sensitivity is not None else float(
            os.environ.get("ZASBIZ_WAKE_SENSITIVITY", "0.5")
        )

        self.handle = pvporcupine.create(
            access_key=access_key,
            keyword_paths=[str(ppn_path)],
            sensitivities=[sens],
        )
        self.frame_length = self.handle.frame_length  # typically 512 @ 16 kHz
        self.sample_rate = self.handle.sample_rate
        self.wake_word = ppn_path.stem
        self.threshold = sens
        log.info(
            "Porcupine wake online | keyword=%s | sensitivity=%.2f | frame_len=%d | sr=%d",
            self.wake_word,
            sens,
            self.frame_length,
            self.sample_rate,
        )

    def feed(self, frame: np.ndarray) -> bool:
        """Feed one Porcupine-sized frame (16-bit PCM int16). Returns True on detection."""
        if frame.dtype != np.int16:
            frame = (np.clip(frame, -1.0, 1.0) * 32767).astype(np.int16)
        # Porcupine expects exactly frame_length samples; caller must size correctly.
        result = self.handle.process(frame.tolist())
        return result >= 0  # >=0 means index of detected keyword; -1 means no match

    def listen_for_wake(self, frames: Iterator[np.ndarray]) -> None:
        """Block until wake word fires. `frames` yields chunks of frame_length samples."""
        log.info("listening for wake word %r", self.wake_word)
        for frame in frames:
            # Caller may give frames of size != frame_length; chop / pad.
            if len(frame) < self.frame_length:
                continue
            for offset in range(0, len(frame) - self.frame_length + 1, self.frame_length):
                chunk = frame[offset : offset + self.frame_length]
                if self.feed(chunk):
                    log.info("WAKE WORD DETECTED")
                    return

    def close(self) -> None:
        try:
            self.handle.delete()
        except Exception:  # noqa: BLE001
            pass


def make_detector_or_none() -> Any:
    """Return a working PorcupineDetector, or None if not configured.

    Useful for the daemon's runtime: if a Porcupine wake is set up, use it;
    otherwise fall back to the openWakeWord 'hey_jarvis' or push-to-talk path.
    """
    if not is_available():
        log.info("Porcupine wake unavailable (not installed or .env not set)")
        return None
    try:
        return PorcupineDetector()
    except RuntimeError as e:
        log.warning("Porcupine init failed: %s", e)
        return None
