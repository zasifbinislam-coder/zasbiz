"""ZasbizOrb — animated Canvas widget that's the visual identity of Zasbiz.

Four states, smoothly transitioning:

  idle      — slow gentle cyan rings, breathing
  listening — red expanding-outward rings (radar style) while mic is recording
  thinking  — gold rings spiraling inward while claude / ollama is generating
  speaking  — green rings pulsing in sync with TTS playback

Pure Tk Canvas + after() — no extra deps. Resize-friendly.
"""
from __future__ import annotations

import math
import tkinter as tk
from typing import Literal

State = Literal["idle", "listening", "thinking", "speaking"]

STATE_PALETTE: dict[State, dict[str, str]] = {
    "idle":      {"core": "#7dd3fc", "ring": "#7dd3fc", "glow": "#0ea5e9"},
    "listening": {"core": "#fca5a5", "ring": "#ef4444", "glow": "#dc2626"},
    "thinking":  {"core": "#fde68a", "ring": "#fbbf24", "glow": "#f59e0b"},
    "speaking":  {"core": "#86efac", "ring": "#22c55e", "glow": "#16a34a"},
}


class ZasbizOrb(tk.Canvas):
    def __init__(self, parent, *, size: int = 96, bg: str = "#0a0f1c") -> None:
        super().__init__(
            parent,
            width=size,
            height=size,
            bg=bg,
            highlightthickness=0,
            bd=0,
        )
        self.size = size
        self.bg_color = bg
        self._state: State = "idle"
        self._frame = 0
        self._after_id: str | None = None
        self._draw()
        self._tick()

    # ---------- public API ----------
    def set_state(self, state: State) -> None:
        if state == self._state:
            return
        self._state = state
        # Don't reset _frame — smooth transition between states

    def state(self) -> State:
        return self._state

    def destroy(self) -> None:
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except Exception:  # noqa: BLE001
                pass
        super().destroy()

    # ---------- animation ----------
    def _tick(self) -> None:
        self._frame += 1
        self._draw()
        # 60ms ≈ ~17 fps — smooth without thrashing CPU
        self._after_id = self.after(60, self._tick)

    def _draw(self) -> None:
        self.delete("all")
        s = self.size
        cx, cy = s / 2, s / 2
        pal = STATE_PALETTE[self._state]
        t = self._frame / 60.0  # seconds-ish

        # Outer halo: soft glow circle, breathing slowly
        breath = (math.sin(t * 1.6) + 1) / 2  # 0..1
        halo_r = s * 0.45 + breath * 4
        self.create_oval(
            cx - halo_r, cy - halo_r, cx + halo_r, cy + halo_r,
            outline=pal["glow"], width=1,
        )

        # State-specific ring choreography
        if self._state == "idle":
            # Two slow concentric rings, breathing in counterpoint
            for k, (rad_mul, phase) in enumerate([(0.32, 0.0), (0.40, math.pi)]):
                br = (math.sin(t * 1.2 + phase) + 1) / 2
                r = s * rad_mul + br * 2
                self.create_oval(
                    cx - r, cy - r, cx + r, cy + r,
                    outline=pal["ring"], width=2,
                )

        elif self._state == "listening":
            # Three rings expanding outward from center (radar / sonar)
            for k in range(3):
                phase = (t * 1.5 + k * 0.4) % 1.0
                r = s * 0.15 + phase * s * 0.3
                # Fade as they expand
                fade_alpha = 1.0 - phase
                width = max(1, int(3 * fade_alpha))
                self.create_oval(
                    cx - r, cy - r, cx + r, cy + r,
                    outline=pal["ring"], width=width,
                )

        elif self._state == "thinking":
            # Spiraling arcs converging inward
            for k in range(4):
                angle = (t * 240 + k * 90) % 360
                r = s * 0.35 - (((t * 0.6 + k * 0.25) % 1.0) * s * 0.08)
                self.create_arc(
                    cx - r, cy - r, cx + r, cy + r,
                    start=angle, extent=60,
                    style=tk.ARC, outline=pal["ring"], width=2,
                )

        elif self._state == "speaking":
            # Pulsing rings in sync with a 3Hz beat (mimics speech rhythm)
            beat = (math.sin(t * 6) + 1) / 2
            for k, rad_mul in enumerate([0.28, 0.36, 0.42]):
                offset = beat * (0.04 - k * 0.012)
                r = s * (rad_mul + offset)
                self.create_oval(
                    cx - r, cy - r, cx + r, cy + r,
                    outline=pal["ring"], width=2,
                )

        # Core: gold Z in a small filled circle, slightly pulsing
        core_r = s * 0.20 + math.sin(t * 2) * 1
        self.create_oval(
            cx - core_r, cy - core_r, cx + core_r, cy + core_r,
            fill=self.bg_color, outline=pal["core"], width=2,
        )
        # The Z mark
        z_size = int(s * 0.22)
        self.create_text(
            cx, cy + 1,
            text="Z",
            fill="#fbbf24",
            font=("Segoe UI", z_size, "bold"),
        )
