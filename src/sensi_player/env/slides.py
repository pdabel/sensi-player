"""Stop men from jumping off the pitch when they get up from a slide tackle.

It is a bug in the game (docs/ram_notes.md, 27 Dec 2026). A slide aims at a point
about 1000 units ahead, and the man still has that target while he lies there. If
the game sends him to the ball on the frame he gets up, he lands on the target
instead, and is missing until he has walked back. It is rare in a match, but the lessons
have few opponents and many slides, and lost men in a quarter of the tries.
"""

from __future__ import annotations

from collections.abc import Mapping

from sensi_player.game.ram_map import RamField, RamMap
from sensi_player.game.state import PLAYERS_PER_TEAM

DOWN = 1  # high byte of the state word: on the ground after a slide
FAR = 20  # pitch units; a nearer target does no harm
_KEYS = ("state", "speed", "target_x", "target_y")


def slide_fields(ram_map: RamMap) -> list[RamField]:
    """What must be sampled besides the match view."""
    return ram_map.select([f"player{k:02d}.{key}" for k in _records() for key in _KEYS])


def _records() -> range:
    return range(2 * PLAYERS_PER_TEAM)


class SlideMender:
    """Gives a man who lies still his own position as target."""

    def __init__(self, ram_map: RamMap) -> None:
        self._targets = [
            [(axis, ram_map.get(f"player{k:02d}.target_{axis}").addr) for axis in "xy"]
            for k in _records()
        ]

    def words(self, values: Mapping[str, int]) -> dict[int, int]:
        """RAM address to value, given the last sampled row."""
        words: dict[int, int] = {}
        for k in _records():
            man = f"player{k:02d}"
            if values[f"{man}.state"] >> 8 != DOWN or values[f"{man}.speed"]:
                continue
            if any(abs(values[f"{man}.target_{a}"] - values[f"{man}.{a}"]) > FAR for a in "xy"):
                words |= {addr: values[f"{man}.{axis}"] for axis, addr in self._targets[k]}
        return words
