"""Speech-to-text — language-aware.

  ZASBIZ_LANG=en  →  Vosk small English model (offline, ~40MB, fast)
  ZASBIZ_LANG=bn  →  Google Web Speech via SpeechRecognition
                      (free, no auth, multilingual including bn-BD/bn-IN,
                       requires internet, light rate-limits)
  ZASBIZ_LANG=any other BCP-47 base → Google Web Speech with that language.

We picked Google Web Speech for non-English because:
- Vosk doesn't ship a Bengali model
- faster-whisper segfaults on this machine
- The free Google endpoint just works; no API key, no signup
"""
from __future__ import annotations

import json
import logging
import os
import zipfile
from pathlib import Path
from typing import Any
from urllib.request import urlretrieve

import numpy as np

log = logging.getLogger("zasbiz.voice.stt")

LANG = os.environ.get("ZASBIZ_LANG", "en").lower()

# Map short language codes to Google's BCP-47 expectation.
GOOGLE_LANG_MAP = {
    "en": "en-US",
    "bn": "bn-BD",
    "hi": "hi-IN",
    "es": "es-ES",
    "fr": "fr-FR",
    "de": "de-DE",
    "ja": "ja-JP",
    "zh": "zh-CN",
}

# Vosk (English-only path)
VOSK_MODEL_NAME = os.environ.get("ZASBIZ_VOSK_MODEL", "vosk-model-small-en-us-0.15")
VOSK_MODEL_DIR = Path(__file__).resolve().parent.parent.parent / ".vosk_models"
VOSK_BASE_URL = "https://alphacephei.com/vosk/models"

_vosk_model: Any = None
_sr_recognizer: Any = None


# ---------- Vosk path ----------
def _ensure_vosk_model() -> Path:
    target = VOSK_MODEL_DIR / VOSK_MODEL_NAME
    if target.is_dir() and any(target.iterdir()):
        return target
    VOSK_MODEL_DIR.mkdir(parents=True, exist_ok=True)
    url = f"{VOSK_BASE_URL}/{VOSK_MODEL_NAME}.zip"
    zip_path = VOSK_MODEL_DIR / f"{VOSK_MODEL_NAME}.zip"
    log.info("downloading Vosk model from %s ...", url)
    urlretrieve(url, str(zip_path))
    log.info("unpacking %s ...", zip_path)
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(VOSK_MODEL_DIR)
    zip_path.unlink(missing_ok=True)
    return target


def _get_vosk_model() -> Any:
    global _vosk_model
    if _vosk_model is None:
        from vosk import Model, SetLogLevel

        SetLogLevel(-1)
        path = _ensure_vosk_model()
        log.info("loading Vosk model from %s", path)
        _vosk_model = Model(str(path))
    return _vosk_model


def _vosk_transcribe(audio: np.ndarray, sample_rate: int) -> dict[str, Any]:
    if audio.size == 0:
        return {"text": "", "duration": 0.0, "backend": "vosk"}
    from vosk import KaldiRecognizer

    pcm16 = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16).tobytes()
    rec = KaldiRecognizer(_get_vosk_model(), sample_rate)
    rec.AcceptWaveform(pcm16)
    final = json.loads(rec.FinalResult())
    return {
        "text": final.get("text", "").strip(),
        "duration": audio.shape[0] / sample_rate,
        "backend": "vosk",
        "raw": final,
    }


# ---------- Google Web Speech path ----------
def _get_sr_recognizer() -> Any:
    global _sr_recognizer
    if _sr_recognizer is None:
        import speech_recognition as sr

        _sr_recognizer = sr.Recognizer()
    return _sr_recognizer


def _google_transcribe(
    audio: np.ndarray, sample_rate: int, language_tag: str
) -> dict[str, Any]:
    if audio.size == 0:
        return {"text": "", "duration": 0.0, "backend": "google"}

    import speech_recognition as sr

    pcm16 = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16).tobytes()
    audio_data = sr.AudioData(pcm16, sample_rate, 2)  # 2 bytes per sample (int16)

    rec = _get_sr_recognizer()
    try:
        text = rec.recognize_google(audio_data, language=language_tag)
    except sr.UnknownValueError:
        text = ""
    except sr.RequestError as e:
        log.warning("Google STT request failed: %s", e)
        return {
            "text": "",
            "duration": audio.shape[0] / sample_rate,
            "backend": "google",
            "error": str(e),
        }
    return {
        "text": text.strip(),
        "duration": audio.shape[0] / sample_rate,
        "backend": "google",
        "language": language_tag,
    }


# ---------- public ----------
def transcribe(audio: np.ndarray, *, sample_rate: int = 16000) -> dict[str, Any]:
    """Transcribe a 1-D float32 numpy array of mono audio. Picks backend by ZASBIZ_LANG."""
    if LANG == "en":
        return _vosk_transcribe(audio, sample_rate)

    google_tag = GOOGLE_LANG_MAP.get(LANG, LANG)
    return _google_transcribe(audio, sample_rate, google_tag)


# Convenience for diagnostics
def get_model() -> Any:
    """Backward-compat: returns the Vosk model (English path only)."""
    return _get_vosk_model()
