from __future__ import annotations

from sensi_player.game.clock import game_minute


def test_minute_from_two_decimal_digit_bytes() -> None:
    assert game_minute({"match.clock_tens": 8, "match.clock_units": 9}) == 89
    assert game_minute({"match.clock_tens": 8}) is None
