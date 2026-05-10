"""Phase 3b — voice loop for Zasbiz.

Wake word ("hey jarvis") -> record until silence -> STT (faster-whisper)
-> claude -p subprocess -> TTS -> speak. Free-only stack: openWakeWord,
faster-whisper, edge-tts (cloud, no auth) with pyttsx3 offline fallback.
"""

__all__ = []
