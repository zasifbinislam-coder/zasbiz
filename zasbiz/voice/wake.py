"""Wake word detection via openWakeWord.

Three modes, in priority order:

  1. Custom-trained "Zasbiz" model — set `ZASBIZ_CUSTOM_WAKE_MODEL` to the
     path of a .onnx file (typically `zasbiz/voice/wake_models/zasbiz.onnx`)
     produced by training openWakeWord with target_phrase="Zasbiz" on Colab.
     See zasbiz/voice/wake_models/README.md for the recipe.

  2. Pre-trained name — set `ZASBIZ_WAKE_WORD` to one of openWakeWord's
     bundled models: hey_jarvis, alexa, hey_mycroft, hey_rhasspy, timer,
     weather. Auto-downloads on first use.

  3. Default fallback — `hey_jarvis` (closest to the JARVIS-inspired Zasbiz
     vibe, but accuracy depends on accent + mic — may not fire reliably for
     Bengali speakers on Bluetooth mics).
"""
from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from pathlib import Path

import numpy as np

log = logging.getLogger("zasbiz.voice.wake")

# Project-root-relative resolution: ZASBIZ_CUSTOM_WAKE_MODEL may be relative.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

WAKE_WORD = os.environ.get("ZASBIZ_WAKE_WORD", "hey_jarvis")
WAKE_THRESHOLD = float(os.environ.get("ZASBIZ_WAKE_THRESHOLD", "0.5"))
CUSTOM_MODEL_PATH = os.environ.get("ZASBIZ_CUSTOM_WAKE_MODEL", "").strip()


def _resolve_custom_path(p: str) -> Path:
    path = Path(p)
    if not path.is_absolute():
        path = _PROJECT_ROOT / path
    return path


class WakeDetector:
    def __init__(
        self,
        *,
        wake_word: str = WAKE_WORD,
        threshold: float = WAKE_THRESHOLD,
        custom_model_path: str = CUSTOM_MODEL_PATH,
    ) -> None:
        from openwakeword.model import Model
        from openwakeword.utils import download_models

        self.threshold = threshold

        if custom_model_path:
            path = _resolve_custom_path(custom_model_path)
            if not path.exists():
                raise FileNotFoundError(
                    f"ZASBIZ_CUSTOM_WAKE_MODEL points at {path} which doesn't exist. "
                    "See zasbiz/voice/wake_models/README.md for how to train one."
                )
            # openWakeWord uses the file stem as the score key
            self.wake_word = path.stem
            log.info("loading CUSTOM openWakeWord model from %s (key=%s)", path, self.wake_word)
            self.model = Model(
                wakeword_models=[str(path)],
                inference_framework="onnx",
            )
        else:
            self.wake_word = wake_word
            log.info("ensuring openWakeWord pre-trained model %r is downloaded...", wake_word)
            download_models([wake_word])
            log.info("loading openWakeWord pre-trained model %r", wake_word)
            self.model = Model(
                wakeword_models=[wake_word],
                inference_framework="onnx",
            )

    def feed(self, frame: np.ndarray) -> bool:
        """Feed one ~80ms frame of audio. Returns True on detection."""
        if frame.dtype != np.int16:
            frame_int16 = (np.clip(frame, -1.0, 1.0) * 32767).astype(np.int16)
        else:
            frame_int16 = frame
        scores = self.model.predict(frame_int16)
        score = float(scores.get(self.wake_word, 0.0))
        return score >= self.threshold

    def listen_for_wake(self, frames: Iterator[np.ndarray]) -> None:
        """Block until wake word fires. `frames` is a generator of audio chunks."""
        log.info("listening for wake word %r (threshold %.2f)", self.wake_word, self.threshold)
        for frame in frames:
            if self.feed(frame):
                log.info("WAKE WORD DETECTED")
                self.model.reset()
                return
