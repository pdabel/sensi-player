"""The match clock, in game minutes.

The game keeps the minute as two decimal digits in separate bytes, ready to
draw, rather than as one number (docs/ram_notes.md, 19 Dec 2026).
"""

from __future__ import annotations

from collections.abc import Mapping


def game_minute(values: Mapping[str, int]) -> int | None:
    """Minutes on the match clock, 0..90; None if the clock was not sampled."""
    tens, units = values.get("match.clock_tens"), values.get("match.clock_units")
    if tens is None or units is None:
        return None
    return 10 * tens + units
