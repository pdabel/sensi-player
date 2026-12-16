"""Recorded input: the ``frame u d l r f mouse`` files default.lua writes and replays.

A recording made from a cold boot replays at the same emulated moments on the
next boot, which is how a match starts with no hands on the keyboard
(decision 0005). Python only checks and summarises these files; playback runs
inside the emulator so telnet latency cannot shift a press.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sensi_player.bridge.joystick import NEUTRAL, Joystick

PAL_HZ = 50


@dataclass(frozen=True)
class InputEvent:
    """Input changes at ``frame`` (vsyncs since emulator start).

    ``mouse`` is the left mouse button in port 0, which the cracktro on the
    cracked disk waits for before the game loads.
    """

    frame: int
    stick: Joystick
    mouse: bool = False


def parse_inputs(text: str) -> list[InputEvent]:
    events: list[InputEvent] = []
    for number, line in enumerate(text.splitlines(), start=1):
        body = line.split("#", 1)[0].strip()
        if not body:
            continue
        words = body.split()
        if len(words) not in (6, 7) or not all(w.lstrip("-").isdigit() for w in words):
            raise ValueError(f"line {number}: expected 'frame u d l r f [mouse]', got {line!r}")
        frame, *bits = (int(w) for w in words)
        if any(b not in (0, 1) for b in bits):
            raise ValueError(f"line {number}: input values must be 0 or 1")
        if events and frame < events[-1].frame:
            raise ValueError(f"line {number}: frame {frame} is before {events[-1].frame}")
        u, d, left, r, f, *m = (b == 1 for b in bits)
        stick = Joystick(up=u, down=d, left=left, right=r, fire=f)
        events.append(InputEvent(frame, stick, mouse=bool(m and m[0])))
    return events


def load_inputs(path: Path) -> list[InputEvent]:
    return parse_inputs(path.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class InputSummary:
    events: int
    presses: int
    last_frame: int
    ends_released: bool

    def describe(self) -> str:
        seconds = self.last_frame / PAL_HZ
        tail = "" if self.ends_released else "; WARNING: the stick is still held at the end"
        return f"{self.events} changes, {self.presses} presses, last at {seconds:.1f} s{tail}"


def _idle(e: InputEvent) -> bool:
    return e.stick == NEUTRAL and not e.mouse


def summarize(events: list[InputEvent]) -> InputSummary:
    """Counts a press each time input leaves the idle state (stick neutral, mouse up)."""
    idle_before = [True, *(_idle(e) for e in events)]
    presses = sum(
        1 for was_idle, e in zip(idle_before, events, strict=False) if was_idle and not _idle(e)
    )
    return InputSummary(
        events=len(events),
        presses=presses,
        last_frame=events[-1].frame if events else 0,
        ends_released=not events or _idle(events[-1]),
    )
