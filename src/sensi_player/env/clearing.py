"""Keep some or all of the other team out of the way, so the policy learns in steps.

Their positions are written to RAM before every decision (decision 0010).
They line up beside the pitch, level with our own half: men who were sent off
walk along the same strip, so the game copes with players there.
"""

from __future__ import annotations

from collections.abc import Mapping

from sensi_player.game.match_view import HALF_LENGTH, HALF_WIDTH, ViewBuilder, from_attack_frame
from sensi_player.game.ram_map import RamMap
from sensi_player.game.state import PLAYERS_PER_TEAM, Point, human_side

ASIDE_X = HALF_WIDTH + 68.0  # pitch units from the centre line, 68 past the touchline
FIRST_Y = -HALF_LENGTH + 10.0  # attack frame: beside our own goal line
SPACING = 25.0  # apart, so they do not jostle


class Clearing:
    """Works out what to write; the addresses are looked up once, not every step."""

    def __init__(self, ram_map: RamMap, views: ViewBuilder) -> None:
        self._views = views
        self._addresses = [
            (ram_map.get(f"player{k:02d}.x").addr, ram_map.get(f"player{k:02d}.y").addr)
            for k in range(2 * PLAYERS_PER_TEAM)
        ]

    def words(self, values: Mapping[str, int], staying: int = 0) -> dict[int, int]:
        """RAM address to value for the other team, given the last sampled row.

        ``staying`` of them are left alone: the keeper first, then in the order
        of the player table, which runs from defence to attack.
        """
        side = human_side(values)
        words: dict[int, int] = {}
        for i, k in enumerate(self._views.their_records(values)[staying:]):
            at = from_attack_frame(Point(ASIDE_X, FIRST_Y + i * SPACING), side)
            x_addr, y_addr = self._addresses[k]
            words[x_addr], words[y_addr] = round(at.x), round(at.y)
        return words
