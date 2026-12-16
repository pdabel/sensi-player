from __future__ import annotations

import pytest

from sensi_player.bridge.inputs import InputEvent, parse_inputs, summarize
from sensi_player.bridge.joystick import FIRE, NEUTRAL, Joystick

RECORDING = """# frame up down left right fire mouse
1 0 0 0 0 0 0
40 0 0 0 0 0 1
42 0 0 0 0 0 0
100 0 0 0 0 1
104 0 0 0 0 0
150 0 1 0 0 0
151 0 1 0 0 1
160 0 0 0 0 0
"""


def test_parse_reads_events_in_order() -> None:
    events = parse_inputs(RECORDING)
    assert events[1] == InputEvent(40, NEUTRAL, mouse=True)
    assert events[3] == InputEvent(100, FIRE)
    assert events[6] == InputEvent(151, Joystick(down=True, fire=True))
    assert events[-1] == InputEvent(160, NEUTRAL)


def test_summary_counts_presses_from_neutral() -> None:
    s = summarize(parse_inputs(RECORDING))
    assert (s.events, s.presses, s.last_frame, s.ends_released) == (8, 3, 160, True)
    assert s.describe() == "8 changes, 3 presses, last at 3.2 s"
    held = summarize(parse_inputs("5 0 0 0 0 1\n"))
    assert "still held" in held.describe()


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("1 0 0 0 0\n", "expected"),
        ("1 0 0 0 0 0 0 0\n", "expected"),
        ("1 0 0 0 0 2\n", "0 or 1"),
        ("5 0 0 0 0 0\n3 0 0 0 0 0\n", "before"),
        ("1 1 1 0 0 0\n", "up and down"),
    ],
)
def test_parse_rejects_bad_lines(text: str, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        parse_inputs(text)
