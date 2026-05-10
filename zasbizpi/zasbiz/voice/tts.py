"""Text-to-speech — language-aware.

  ZASBIZ_LANG=en  →  en-GB-RyanNeural    (British male, JARVIS aesthetic)
  ZASBIZ_LANG=bn  →  bn-BD-PradeepNeural  (Bangladesh male)
  Other            →  best-effort default for that locale

Override the auto-pick with ZASBIZ_TTS_VOICE explicitly.

Backends:
  edge-tts (default): Microsoft Edge "Read aloud" neural voices via free
    unauthenticated endpoint. High quality, requires internet, no API key.
  pyttsx3 (fallback): Windows SAPI5. Robotic but offline. Auto-engages if
    edge-tts call fails.
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import tempfile
from pathlib import Path

log = logging.getLogger("zasbiz.voice.tts")

LANG = os.environ.get("ZASBIZ_LANG", "en").lower()

DEFAULT_VOICE_BY_LANG = {
    "en": "en-GB-RyanNeural",
    "bn": "bn-BD-PradeepNeural",
    "hi": "hi-IN-MadhurNeural",
    "es": "es-ES-AlvaroNeural",
    "fr": "fr-FR-HenriNeural",
    "de": "de-DE-ConradNeural",
    "ja": "ja-JP-KeitaNeural",
    "zh": "zh-CN-YunxiNeural",
}

EDGE_VOICE = os.environ.get(
    "ZASBIZ_TTS_VOICE", DEFAULT_VOICE_BY_LANG.get(LANG, DEFAULT_VOICE_BY_LANG["en"])
)
TTS_BACKEND = os.environ.get("ZASBIZ_TTS", "edge").lower()


def _edge_synth(text: str, voice: str) -> bytes:
    import edge_tts

    async def _run() -> bytes:
        communicate = edge_tts.Communicate(text=text, voice=voice)
        buf = io.BytesIO()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                buf.write(chunk["data"])
        return buf.getvalue()

    return asyncio.run(_run())


def _sapi_speak(text: str) -> None:
    """Offline fallback: Windows SAPI via pyttsx3, or espeak-ng on Linux."""
    import platform
    import shutil
    import subprocess

    if platform.system() == "Windows":
        import pyttsx3

        engine = pyttsx3.init()
        engine.setProperty("rate", 175)
        engine.say(text)
        engine.runAndWait()
        engine.stop()
        return

    # Linux / macOS: prefer espeak-ng (lightweight, offline).
    espeak = shutil.which("espeak-ng") or shutil.which("espeak")
    if espeak:
        subprocess.run(
            [espeak, "-s", "175", text],
            check=False,
            capture_output=True,
            timeout=30,
        )
        return

    # macOS fallback
    say = shutil.which("say")
    if say:
        subprocess.run([say, text], check=False, timeout=30)
        return

    log.warning("no offline TTS engine available; reply was not spoken")


def synthesize_to_file(text: str, *, voice: str = EDGE_VOICE) -> Path | None:
    try:
        data = _edge_synth(text, voice)
    except Exception as e:  # noqa: BLE001
        log.warning("edge-tts failed: %s", e)
        return None
    path = Path(tempfile.gettempdir()) / f"zasbiz_tts_{os.getpid()}.mp3"
    path.write_bytes(data)
    return path


def speak(text: str) -> None:
    text = text.strip()
    if not text:
        return

    log.info("speaking %d chars via %s (voice=%s)", len(text), TTS_BACKEND, EDGE_VOICE)
    if TTS_BACKEND == "edge":
        path = synthesize_to_file(text)
        if path is not None:
            try:
                from .audio import play_file

                play_file(str(path))
                return
            except Exception as e:  # noqa: BLE001
                log.warning("playback failed: %s — falling back to SAPI", e)
            finally:
                try:
                    path.unlink()
                except OSError:
                    pass

    try:
        _sapi_speak(text)
    except Exception as e:  # noqa: BLE001
        log.error("SAPI speak failed too: %s", e)
