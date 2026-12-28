"""Add opponents one by one, as fast as the bot can cope.

Straight from an empty goal to eleven men it scored once in 966 tries (Paul's Mac,
27 Dec 2026), which leaves nothing to learn from. So their keeper comes on first,
then the defence, midfield and attack, and each man only once the bot scores in
half of its tries against the ones before him.
"""

from __future__ import annotations

from collections import deque

from sensi_player.game.state import PLAYERS_PER_TEAM

WINDOW = 100  # tries at the current number of opponents
PASS_RATE = 0.5  # of them scored in, for the next man to come on


class Ramp:
    """Keeps the score at one number of opponents and says when to add a man."""

    def __init__(self, opponents: int) -> None:
        self.opponents = opponents
        self._scored: deque[bool] = deque(maxlen=WINDOW)

    def choices(self) -> tuple[int, ...]:
        """What each try draws from: three in four have the current number, the rest fewer.

        The easier ones keep goals coming, and keep it from forgetting them.
        """
        fewer = tuple(range(self.opponents))
        return fewer + (self.opponents,) * max(3 * len(fewer), 1)

    def add(self, opponents: int, scored: bool) -> bool:
        """Count a try; True if a man comes on now."""
        if opponents != self.opponents:
            return False
        self._scored.append(scored)
        ready = len(self._scored) == WINDOW and sum(self._scored) >= PASS_RATE * WINDOW
        if not ready or self.opponents == PLAYERS_PER_TEAM:
            return False
        self.opponents += 1
        self._scored.clear()
        return True
