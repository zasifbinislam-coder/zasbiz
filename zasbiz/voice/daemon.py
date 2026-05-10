"""Voice daemon: hotkey -> record -> STT -> Claude -> TTS, on loop.

Default trigger is push-to-talk via a global hotkey (ctrl+alt+z) — proved
to be more reliable than wake-word detection on this hardware/accent combo.
Wake-word mode is still available via --use-wake-word for anyone whose
mic and accent the pre-trained models actually catch.

Run:
    python -m zasbiz.voice                # push-to-talk (recommended)
    python -m zasbiz.voice --use-wake-word
    python -m zasbiz.voice --once         # one shot then exit (PTT)
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from .audio import (
    FRAME_SAMPLES,
    SAMPLE_RATE,
    play_pcm,
    record_until_silence,
    stream_frames,
)
from .bridge import ask_claude
from .stt import transcribe
from .tts import speak

log = logging.getLogger("zasbiz.voice")

HOTKEY = os.environ.get("ZASBIZ_HOTKEY", "ctrl+alt+z")
LANG = os.environ.get("ZASBIZ_LANG", "en").lower()

PHRASES = {
    "en": {
        "greet": "Zasbiz online. Press control alt z to talk.",
        "no_catch": "I didn't catch that, Sir.",
        "goodbye": "Goodbye, Sir.",
        "error": "Apologies, Sir. Something went wrong.",
    },
    "bn": {
        "greet": "Zasbiz online ache, Sir. Kotha bolar jonno control alt z chapun.",
        "no_catch": "Maf korben Sir, ami sunini.",
        "goodbye": "Bidaya, Sir.",
        "error": "Maf korben Sir, kichu samasya hoyeche.",
    },
}


def phrase(key: str) -> str:
    return PHRASES.get(LANG, PHRASES["en"])[key]


def _confirmation_beep(*, hz: int = 880, seconds: float = 0.12) -> None:
    import numpy as np

    fs = SAMPLE_RATE
    t = np.linspace(0, seconds, int(seconds * fs), False)
    tone = (0.18 * np.sin(2 * np.pi * hz * t)).astype(np.float32)
    play_pcm(tone, sample_rate=fs)


def _setup_logging() -> None:
    log_dir = Path(__file__).resolve().parent.parent.parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler(log_dir / "zasbiz_voice.log", encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )


def _capture_and_dispatch(*, continue_after: bool) -> bool:
    """Beep, record until silence, transcribe, ask Claude, speak reply."""
    _confirmation_beep()

    log.info("recording user query…")
    audio = record_until_silence(max_seconds=12.0, silence_seconds=1.2)
    log.info("transcribing %.2fs audio…", audio.shape[0] / SAMPLE_RATE)
    result = transcribe(audio)
    text = result["text"].strip()
    log.info("user said: %r", text)

    if not text:
        speak(phrase("no_catch"))
        return False

    log.info("dispatching to Claude Code…")
    reply = ask_claude(text, continue_last=continue_after)
    log.info("Claude replied (%d chars)", len(reply))
    if reply:
        speak(reply)
    # low beep so you know we're back to idle
    _confirmation_beep(hz=440, seconds=0.08)
    return True


def _run_pushtotalk(*, continue_conversations: bool, once: bool) -> int:
    import keyboard  # pip install keyboard, no admin needed on Windows

    speak(phrase("greet"))
    log.info("push-to-talk armed: hotkey=%s lang=%s", HOTKEY, LANG)
    print(f"\n  ▶ press {HOTKEY.upper()} anywhere on the system to talk to Zasbiz")
    print(f"  ▶ language: {LANG} (set ZASBIZ_LANG=bn or other to change)")
    print("  ▶ Ctrl-C in this window to quit\n")

    try:
        while True:
            keyboard.wait(HOTKEY)
            log.info("hotkey pressed")
            try:
                _capture_and_dispatch(continue_after=continue_conversations)
            except Exception as e:  # noqa: BLE001
                log.exception("interaction failed")
                speak(phrase("error"))
            if once:
                break
    except KeyboardInterrupt:
        log.info("interrupted")
    speak(phrase("goodbye"))
    return 0


def _run_wake_word(*, continue_conversations: bool, once: bool) -> int:
    """Original wake-word flow — kept for users where pre-trained models work."""
    from .wake import WakeDetector

    detector = WakeDetector()
    speak(phrase("greet"))
    log.info("wake-word armed: %s (threshold %.2f)", detector.wake_word, detector.threshold)

    try:
        while True:
            detector.listen_for_wake(stream_frames())
            try:
                _capture_and_dispatch(continue_after=continue_conversations)
            except Exception as e:  # noqa: BLE001
                log.exception("interaction failed")
                speak(phrase("error"))
            if once:
                break
    except KeyboardInterrupt:
        log.info("interrupted")
    speak(phrase("goodbye"))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Zasbiz voice daemon")
    parser.add_argument(
        "--use-wake-word",
        action="store_true",
        help="use openWakeWord 'hey jarvis' instead of push-to-talk",
    )
    parser.add_argument("--once", action="store_true", help="exit after one interaction")
    parser.add_argument(
        "--continue-conversations",
        action="store_true",
        help="use 'claude --continue' so multi-turn voice exchanges share context",
    )
    args = parser.parse_args()

    _setup_logging()
    log.info(
        "Zasbiz voice daemon starting (mode=%s, sample_rate=%d, frame=%d)",
        "wake-word" if args.use_wake_word else "push-to-talk",
        SAMPLE_RATE,
        FRAME_SAMPLES,
    )

    if args.use_wake_word:
        return _run_wake_word(
            continue_conversations=args.continue_conversations, once=args.once
        )
    return _run_pushtotalk(
        continue_conversations=args.continue_conversations, once=args.once
    )


if __name__ == "__main__":
    sys.exit(main())
