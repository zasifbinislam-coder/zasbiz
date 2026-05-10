"""Audio capture and playback. 16 kHz mono is the universal STT/wakeword target."""
from __future__ import annotations

import logging
import queue
from collections.abc import Iterator
from typing import Any

import numpy as np
import sounddevice as sd

log = logging.getLogger("zasbiz.voice.audio")

SAMPLE_RATE = 16000
CHANNELS = 1
DTYPE: str = "float32"
FRAME_SAMPLES = 1280  # 80ms @ 16kHz; matches openWakeWord's expected chunk size


def list_devices() -> list[dict[str, Any]]:
    return [dict(d) for d in sd.query_devices()]


def stream_frames(
    *,
    sample_rate: int = SAMPLE_RATE,
    frame_samples: int = FRAME_SAMPLES,
) -> Iterator[np.ndarray]:
    """Yield mono float32 audio frames from the default input device, indefinitely.

    Each yielded frame is `frame_samples` long. Caller controls when to stop by
    breaking the loop or calling close on the generator.
    """
    q: queue.Queue[np.ndarray] = queue.Queue()

    def callback(indata, frames, time_info, status):  # noqa: ARG001
        if status:
            log.warning("input stream status: %s", status)
        q.put(indata[:, 0].astype(np.float32, copy=True))

    with sd.InputStream(
        samplerate=sample_rate,
        channels=CHANNELS,
        dtype=DTYPE,
        blocksize=frame_samples,
        callback=callback,
    ):
        log.debug("input stream open at %d Hz, frames=%d", sample_rate, frame_samples)
        try:
            while True:
                yield q.get()
        finally:
            log.debug("input stream closed")


def record_until_silence(
    *,
    max_seconds: float = 15.0,
    silence_seconds: float = 1.5,
    silence_threshold: float = 0.01,
    sample_rate: int = SAMPLE_RATE,
    frame_samples: int = FRAME_SAMPLES,
) -> np.ndarray:
    """Record audio until N seconds of low-volume frames are observed.

    Returns the full captured audio as a 1-D float32 numpy array.
    Stops at `max_seconds` regardless, as a safety cap.
    """
    frames: list[np.ndarray] = []
    silent_frames_needed = int(silence_seconds * sample_rate / frame_samples)
    max_frames = int(max_seconds * sample_rate / frame_samples)
    silent_streak = 0
    voiced_seen = False

    log.info("recording (max %.1fs, stop after %.1fs silence)", max_seconds, silence_seconds)
    for i, frame in enumerate(stream_frames(sample_rate=sample_rate, frame_samples=frame_samples)):
        frames.append(frame)
        peak = float(np.max(np.abs(frame)))
        if peak >= silence_threshold:
            voiced_seen = True
            silent_streak = 0
        else:
            silent_streak += 1
        if voiced_seen and silent_streak >= silent_frames_needed:
            log.info("silence detected, stopping at %.2fs", (i + 1) * frame_samples / sample_rate)
            break
        if i + 1 >= max_frames:
            log.info("max duration reached, stopping")
            break

    return np.concatenate(frames) if frames else np.zeros(0, dtype=np.float32)


def play_pcm(audio: np.ndarray, *, sample_rate: int = SAMPLE_RATE) -> None:
    """Block-play a 1-D float32 numpy array on the default output device."""
    if audio.size == 0:
        return
    sd.play(audio, sample_rate)
    sd.wait()


def play_file(path: str) -> None:
    """Block-play an audio file (wav/mp3/etc.) using soundfile + sounddevice."""
    import soundfile as sf

    data, fs = sf.read(path, dtype="float32", always_2d=False)
    sd.play(data, fs)
    sd.wait()
