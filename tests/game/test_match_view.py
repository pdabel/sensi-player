from __future__ import annotations

from collections.abc import Callable

import pytest

from sensi_player.game.match_view import MatchView, ViewBuilder, to_attack_frame, view_fields
from sensi_player.game.ram_map import load_ram_map
from sensi_player.game.restarts import RestartKind
from sensi_player.game.state import Point

Rows = Callable[..., dict[str, int]]
RAM = load_ram_map()


def build(values: dict[str, int]) -> MatchView:
    return ViewBuilder(RAM).build(7, values)


def test_rows_hold_exactly_the_fields_read(match_row: Rows) -> None:
    assert {f.name for f in view_fields(RAM)} == set(match_row())


def test_attack_frame_is_a_half_turn() -> None:
    # Block A attacks the bottom goal (high y); the throw-in from (561, 73) was
    # on its left, near its own corner flag (docs/ram_notes.md).
    assert to_attack_frame(Point(561, 73), "a") == Point(-257, -296)
    assert to_attack_frame(Point(49, 126), "b") == Point(-255, 243)


def test_kick_off_from_a_real_match(match_row: Rows) -> None:
    v = build(match_row("kickoff"))
    assert (v.side, v.in_play, v.minute) == ("a", False, 0)
    assert (v.ball.x, v.ball.y) == (0, 0)
    assert v.us[0].at.y < -300 and v.them[0].at.y > 300
    assert v.my_man == 10 and v.their_man is None
    assert v.restart is RestartKind.KICK_OFF and v.restart_ours is True


def test_their_free_kick_seen_from_block_b(match_row: Rows) -> None:
    v = build(match_row("their_free_kick"))
    assert v.side == "b" and v.restart is RestartKind.FREE_KICK and v.restart_ours is False
    assert v.my_man is None and v.their_man == 8
    assert v.us[0].at.y < -300 and v.ball.y < 0


def test_score_stays_with_the_club_when_blocks_swap(match_row: Rows) -> None:
    v = build(match_row("open_play_second_half"))
    assert (v.side, v.score_us, v.score_them) == ("a", 0, 7)
    # Our club has the first half of the player table but plays as block B here,
    # and the computer had scored five by then.
    v = build(match_row("their_free_kick"))
    assert (v.side, v.score_us, v.score_them) == ("b", 0, 5)


def test_sent_off_and_booked(match_row: Rows) -> None:
    v = build(match_row("two_sent_off"))
    assert [i for i, m in enumerate(v.us) if m.sent_off] == [2, 10]
    assert v.us[1].booked and not v.us[2].booked


def test_last_touch(match_row: Rows) -> None:
    assert build(match_row("open_play_second_half")).we_touched_last is True
    assert build(match_row(**{"match.ball_carrier_ptr": 0})).we_touched_last is None


def test_refuses_a_row_from_the_menus(match_row: Rows) -> None:
    with pytest.raises(ValueError, match="is a match running"):
        build(match_row(**{"team_a.first_player_ptr": 0}))
