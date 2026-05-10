"""Wake word detection via openWakeWord.

Default wake word: "hey jarvis" (pre-trained model included with openWakeWord,
fits the JARVIS-inspired Zasbiz vibe). The package auto-downloads the model
on first instantiation.

Override via env ZASBIZ_WAKE_WORD (must match an available openWakeWord model
name like 'hey_jarvis', 'alexa', 'hey_mycroft', etc.).
"""
from __future__ import annotations

import logging
import os
from collections.abc import Iterator

import numpy as np

log = logging.getLogger("zasbiz.voice.wake")

WAKE_WORD = os.environ.get("ZASBIZ_WAKE_WORD", "hey_jarvis")
WAKE_THRESHOLD = float(os.environ.get("ZASBIZ_WAKE_THRESHOLD", "0.5"))


class WakeDetector:
    def __init__(self, *, wake_word: str = WAKE_WORD, threshold: float = WAKE_THRESHOLD) -> None:
        from openwakeword.model import Model
        from openwakeword.utils import download_models

        self.wake_word = wake_word
        self.threshold = threshold

        log.info("ensuring openWakeWord models are available...")
        download_models([wake_word])

        log.info("loading openWakeWord model %r", wake_word)
        self.model = Model(wakeword_models=[wake_word], inference_framework="onnx")

    def feed(self, frame: np.ndarray) -> bool:
        """Feed one ~80ms frame of int16-equivalent audio. Returns True on detection."""
        # openWakeWord expects int16 PCM samples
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
