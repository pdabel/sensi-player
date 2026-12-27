from __future__ import annotations

import pytest

from sensi_player.game.restarts import RestartKind
from sensi_player.game.state import GameState, Point, build_state, game_minute, our_score

BASE = 0xC1BEE2
SIZE = 98


def values(**over: int) -> dict[str, int]:
    v = {
        "team_a.controlled_player_ptr": BASE + 3 * SIZE,
        "team_b.controlled_player_ptr": BASE + 15 * SIZE,
        "team_a.ctrl_x": 250,
        "team_a.ctrl_x_frac": 32768,
        "team_a.ctrl_y": 300,
        "team_a.ctrl_y_frac": 0,
        "goal_top.x": 268,
        "goal_top.y": 49,
        "goal_bottom.x": 268,
        "goal_bottom.y": 698,
        "player00.x": 270,
        "player00.y": 80,
        "player11.x": 270,
        "player11.y": 660,
        "ball.x": 300,
        "ball.x_frac": 16384,
        "ball.y": 400,
        "match.phase": 100,
        "match.ball_carrier_ptr": BASE + 3 * SIZE,
        "score.team_a": 1,
        "score.team_b": 2,
    }
    v.update(over)
    return v


def test_builds_positions_and_ends() -> None:
    s = build_state(7, values(), "a", BASE, SIZE)
    assert s.me == Point(250.5, 300.0)
    assert s.ball == Point(300.25, 400.0)
    assert (s.my_record, s.carrier_record) == (3, 3)
    assert s.own_goal == Point(304, 49) and s.attack_goal == Point(304, 698)
    assert (s.score_us, s.score_them, s.in_play, s.i_have_ball) == (1, 2, True, True)


def test_ends_follow_our_keeper_after_half_time() -> None:
    s = build_state(7, values(**{"player00.y": 670}), "a", BASE, SIZE)
    assert s.attack_goal == Point(304, 49)


def test_no_controlled_player() -> None:
    s = build_state(7, values(**{"team_a.controlled_player_ptr": 0}), "a", BASE, SIZE)
    assert s.me is None and not s.i_have_ball
    assert isinstance(s, GameState)


def test_bad_side() -> None:
    with pytest.raises(ValueError):
        build_state(0, values(), "c", BASE, SIZE)


def test_minute_from_clock_digits() -> None:
    s = build_state(7, values(**{"match.clock_tens": 4, "match.clock_units": 5}), "a", BASE, SIZE)
    assert s.minute == 45
    assert build_state(7, values(), "a", BASE, SIZE).minute is None
    assert game_minute({"match.clock_tens": 9, "match.clock_units": 0}) == 90


def test_restart_kind_and_taker_while_play_is_stopped() -> None:
    assert build_state(7, values(), "a", BASE, SIZE).restart is None
    out = build_state(7, values(**{"match.phase": 19}), "a", BASE, SIZE)
    assert out.restart is RestartKind.THROW_IN
    assert out.restart_ours is None
    assert not out.restart_ready
    ready = values(
        **{
            "match.phase": 102,
            "match.restart_code": 2,
            "match.team_in_possession_ptr": 0xA0,
            "team_a.opposing_team_ptr": 0xB0,
            "team_b.opposing_team_ptr": 0xA0,
            "team_b.ctrl_x": 300,
            "team_b.ctrl_y": 500,
        }
    )
    s = build_state(7, ready, "a", BASE, SIZE)
    assert (s.restart, s.restart_ours, s.restart_ready) == (RestartKind.GOAL_KICK, True, True)
    assert build_state(7, ready, "b", BASE, SIZE).restart_ours is False
    assert build_state(7, values(**{"match.phase": 101}), "a", BASE, SIZE).restart is None


def test_their_man_is_the_controlled_outfield_player() -> None:
    v = values(**{"team_b.ctrl_x": 310, "team_b.ctrl_y": 420})
    assert build_state(7, v, "a", BASE, SIZE).their_man == Point(310, 420)
    keeper = {**v, "team_b.controlled_player_ptr": BASE + 11 * SIZE}
    assert build_state(7, keeper, "a", BASE, SIZE).their_man is None
    assert build_state(7, values(), "a", BASE, SIZE).their_man is None


def test_opponents_are_the_other_half_of_the_table_without_the_keeper() -> None:
    v = values(**{"player01.x": 1, "player01.y": 2, "player12.x": 3, "player12.y": 4})
    v.update({"team_b.ctrl_x": 0, "team_b.ctrl_y": 0})
    assert build_state(7, v, "a", BASE, SIZE).opponents == (Point(3, 4),)
    assert build_state(7, v, "a", BASE, SIZE).teammates == (Point(1, 2),)
    mine = {**v, "team_a.controlled_player_ptr": BASE + SIZE}
    assert build_state(7, mine, "a", BASE, SIZE).teammates == ()
    sent_off = {**v, "player12.cards": -1}
    assert build_state(7, sent_off, "a", BASE, SIZE).opponents == ()
    assert build_state(7, v, "b", BASE, SIZE).opponents == (Point(1, 2),)


def test_score_belongs_to_the_club_not_the_block() -> None:
    swapped = {"team_a.first_player_ptr": BASE + 11 * SIZE, "team_b.first_player_ptr": BASE}
    assert our_score(values(**swapped), "b") == (1, 2)
    assert our_score(values(**swapped), "a") == (2, 1)
