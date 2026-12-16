"""Recorded joystick input: the ``frame u d l r f`` files default.lua writes and replays.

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
    """The stick changes to ``stick`` at ``frame`` (vsyncs since emulator start)."""

    frame: int
    stick: Joystick


def parse_inputs(text: str) -> list[InputEvent]:
    events: list[InputEvent] = []
    for number, line in enumerate(text.splitlines(), start=1):
        body = line.split("#", 1)[0].strip()
        if not body:
            continue
        words = body.split()
        if len(words) != 6 or not all(w.lstrip("-").isdigit() for w in words):
            raise ValueError(f"line {number}: expected 'frame u d l r f', got {line!r}")
        frame, *bits = (int(w) for w in words)
        if any(b not in (0, 1) for b in bits):
            raise ValueError(f"line {number}: stick values must be 0 or 1")
        if events and frame < events[-1].frame:
            raise ValueError(f"line {number}: frame {frame} is before {events[-1].frame}")
        u, d, left, r, f = (b == 1 for b in bits)
        events.append(InputEvent(frame, Joystick(up=u, down=d, left=left, right=r, fire=f)))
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


def summarize(events: list[InputEvent]) -> InputSummary:
    presses = sum(
        1
        for before, after in zip([NEUTRAL, *(e.stick for e in events)], events, strict=False)
        if after.stick != NEUTRAL and before == NEUTRAL
    )
    return InputSummary(
        events=len(events),
        presses=presses,
        last_frame=events[-1].frame if events else 0,
        ends_released=not events or events[-1].stick == NEUTRAL,
    )
