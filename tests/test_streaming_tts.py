"""Sentence-streaming TTS extracts sentences correctly across English and Bengali."""
import os
import time

os.environ.setdefault("ANTHROPIC_API_KEY", "smoke-not-real")

# Patch speak before importing StreamingTts so the worker doesn't blast audio
import zasbiz.voice.tts as _tts_mod
_spoken: list[str] = []
_tts_mod.speak = lambda t: _spoken.append(t)

from zasbiz.voice.streaming_tts import StreamingTts


def _drain(s: StreamingTts, timeout: float = 1.0) -> list[str]:
    """Wait for the worker to consume all queued sentences, then return spoken list."""
    s.end()
    deadline = time.time() + timeout
    while time.time() < deadline and not s.is_finished:
        time.sleep(0.05)
    return list(_spoken)


def setup_function(_):
    _spoken.clear()


def test_english_sentences():
    s = StreamingTts()
    for c in ["Hello ", "Sir. ", "Systems ", "green. ", "Anything ", "else?"]:
        s.feed(c)
    out = _drain(s)
    assert len(out) == 3, f"expected 3, got {len(out)}: {out}"
    assert out[0].endswith(".")
    assert out[-1].endswith("?")


def test_bengali_sentences():
    s = StreamingTts()
    for c in ["সালাম ", "স্যার। ", "সব ", "ঠিক ", "আছে।"]:
        s.feed(c)
    out = _drain(s)
    assert len(out) == 2, f"expected 2 (purna biram), got {len(out)}: {out}"
    assert "।" in out[0]


def test_code_fences_skipped():
    s = StreamingTts()
    for c in ["Here is code: ", "```python\nprint('hi')\n```", " Done."]:
        s.feed(c)
    out = _drain(s)
    # We expect the code block contents to NOT be in spoken sentences
    joined = " ".join(out)
    assert "print" not in joined and "hi" not in joined, f"code leaked into TTS: {out}"


def test_is_finished_transitions():
    s = StreamingTts()
    assert not s.is_finished, "should be alive before end()"
    s.end()
    deadline = time.time() + 1.0
    while time.time() < deadline and not s.is_finished:
        time.sleep(0.02)
    assert s.is_finished, "should be finished after end() drains"


def test_cancel_stops_worker():
    s = StreamingTts()
    s.feed("Hello Sir.")
    s.cancel()
    deadline = time.time() + 1.0
    while time.time() < deadline and not s.is_finished:
        time.sleep(0.02)
    assert s.is_finished
