"""Sentence-by-sentence TTS that runs in parallel with text streaming.

Instead of waiting for the full reply to arrive before speaking, this:

  1. Accepts text chunks from the streaming bridge as they arrive (`feed`).
  2. Buffers chunks and extracts complete sentences using punctuation —
     English `.!?` and Bengali `।` (purna biram).
  3. Pushes each completed sentence onto a queue.
  4. A worker thread pops sentences and speaks them via voice.tts.speak,
     so audio for sentence 1 starts while sentence 3 is still being typed.
  5. When the stream ends (`end`), any leftover buffer becomes the final
     sentence; the worker drains the queue and exits.
  6. `cancel` halts immediately: drops pending sentences, stops sounddevice
     playback, exits the worker.
"""
from __future__ import annotations

import logging
import queue
import re
import threading

import sounddevice as sd

log = logging.getLogger("zasbiz.voice.streaming_tts")

# Match a sentence terminator + following whitespace OR end-of-string.
# Bengali: ।  /  English: . ? !  /  emoticons / abbreviations are NOT detected
# but are rare in Claude replies and would just produce slightly longer chunks.
_SENTENCE_END = re.compile(r"([।!?\.])(?=\s|$)")

MIN_SENTENCE_CHARS = 4  # don't speak fragments like "OK." alone — group them

# Strip noisy markdown so TTS doesn't say "asterisk asterisk bold"
_MD_STRIP_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"```.*?```", re.DOTALL), " "),  # code fences — skip
    (re.compile(r"`([^`]+)`"), r"\1"),
    (re.compile(r"\*\*(.+?)\*\*"), r"\1"),
    (re.compile(r"(?<!\w)\*(.+?)\*(?!\w)"), r"\1"),
    (re.compile(r"(?<!\w)_(.+?)_(?!\w)"), r"\1"),
    (re.compile(r"^#{1,3}\s+", re.MULTILINE), ""),
]


def _scrub_for_tts(text: str) -> str:
    out = text
    for pat, repl in _MD_STRIP_PATTERNS:
        out = pat.sub(repl, out)
    return out.strip()


class StreamingTts:
    """One instance per streaming reply. Threadsafe feed/end/cancel."""

    def __init__(self) -> None:
        self._buf = ""
        self._buf_lock = threading.Lock()
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._cancelled = threading.Event()
        self._inside_fence = False  # toggled when we cross ``` markers
        self._thread = threading.Thread(target=self._worker, daemon=True)
        self._thread.start()

    # ---------- public ----------
    def feed(self, chunk: str) -> None:
        if self._cancelled.is_set() or not chunk:
            return
        with self._buf_lock:
            self._buf += chunk
            self._extract_locked()

    def end(self) -> None:
        if self._cancelled.is_set():
            return
        with self._buf_lock:
            tail = self._buf.strip()
            self._buf = ""
        if tail:
            scrubbed = _scrub_for_tts(tail)
            if scrubbed:
                self._queue.put(scrubbed)
        # Sentinel for the worker
        self._queue.put(None)

    def cancel(self) -> None:
        self._cancelled.set()
        # Drain pending sentences
        try:
            while True:
                self._queue.get_nowait()
        except queue.Empty:
            pass
        self._queue.put(None)
        # Stop any audio that's currently playing
        try:
            sd.stop()
        except Exception:  # noqa: BLE001
            pass

    @property
    def is_finished(self) -> bool:
        """True once the worker has drained all queued sentences and exited.

        Useful for callers (e.g. conversation mode) that need to wait for audio
        to fully stop before re-opening the microphone — otherwise the mic
        captures Zasbiz's own voice and feeds it back as the user's input.
        """
        return not self._thread.is_alive()

    # ---------- internals ----------
    def _extract_locked(self) -> None:
        """Pull complete sentences out of self._buf and push to queue.
        Caller must hold self._buf_lock.
        """
        # Track code fences across chunks — don't speak code blocks.
        # Simple state machine: each occurrence of ``` flips inside_fence.
        while True:
            # If currently inside a fence, look for the closing ```
            if self._inside_fence:
                close_idx = self._buf.find("```")
                if close_idx == -1:
                    return  # whole buffer is inside the fence; wait for more
                # Skip the fence content + closing marker
                self._buf = self._buf[close_idx + 3:]
                self._inside_fence = False
                continue
            # Not inside a fence — does this chunk open one?
            open_idx = self._buf.find("```")
            sentence_match = _SENTENCE_END.search(self._buf)
            if open_idx != -1 and (sentence_match is None or open_idx < sentence_match.start()):
                # Speak everything before the fence opens
                pre = self._buf[:open_idx]
                self._buf = self._buf[open_idx + 3:]
                self._inside_fence = True
                if pre.strip():
                    scrubbed = _scrub_for_tts(pre)
                    if scrubbed:
                        self._queue.put(scrubbed)
                continue
            if sentence_match is None:
                return  # no complete sentence yet — wait for more
            end = sentence_match.end()
            sentence = self._buf[:end].strip()
            self._buf = self._buf[end:].lstrip()
            scrubbed = _scrub_for_tts(sentence)
            if scrubbed and len(scrubbed) >= MIN_SENTENCE_CHARS:
                self._queue.put(scrubbed)
            elif scrubbed:
                # Too short — prepend back to buf so it merges with the next
                with_lock_inverted = self._buf
                self._buf = scrubbed + " " + with_lock_inverted

    def _worker(self) -> None:
        from .tts import speak

        while not self._cancelled.is_set():
            try:
                item = self._queue.get(timeout=60)
            except queue.Empty:
                return
            if item is None:
                return
            try:
                speak(item)
            except Exception as e:  # noqa: BLE001
                log.warning("streaming TTS speak failed: %s", e)
            if self._cancelled.is_set():
                return
