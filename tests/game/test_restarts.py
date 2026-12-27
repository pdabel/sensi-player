from __future__ import annotations

from sensi_player.game.restarts import (
    RESTART_CODES,
    RestartKind,
    RestartTracker,
    is_stoppage,
    restart_kind,
    restart_side,
)

TEAM_A = 0xC0F7C2
TEAM_B = 0xC0F83C


def frame(phase: int, x: float, y: float, **over: int) -> dict[str, int]:
    v = {
        "match.phase": phase,
        "match.restart_code": 3,
        "match.team_in_possession_ptr": TEAM_A,
        "match.ball_carrier_ptr": 0xC1BEE2,
        "match.clock_tens": 1,
        "match.clock_units": 2,
        "ball.x": int(x),
        "ball.y": int(y),
        "carrier.number": 9,
        "team_a.human_flag": 0,
        "team_b.human_flag": 1,
        "team_a.opposing_team_ptr": TEAM_B,
        "team_b.opposing_team_ptr": TEAM_A,
    }
    v.update(over)
    return v


def test_codes_from_recorded_runs() -> None:
    assert restart_kind(1) is restart_kind(2) is RestartKind.GOAL_KICK
    assert restart_kind(4) is restart_kind(5) is RestartKind.CORNER
    for code in (15, 16, 17, 18, 19, 20):
        assert restart_kind(code) is RestartKind.THROW_IN
    assert restart_kind(14) is RestartKind.PENALTY
    assert restart_kind(13) is RestartKind.FREE_KICK
    assert restart_kind(0) is RestartKind.KICK_OFF
    assert restart_kind(77) is RestartKind.UNKNOWN
    assert 100 not in RESTART_CODES and 102 not in RESTART_CODES


def test_stoppage_excludes_play_and_the_stopping_blip() -> None:
    assert not is_stoppage(100)
    assert not is_stoppage(101)
    assert is_stoppage(102)
    assert is_stoppage(19)


def test_side_comes_from_the_blocks_pointing_at_each_other() -> None:
    assert restart_side(frame(102, 0, 0)) == "a"
    assert restart_side(frame(102, 0, 0, **{"match.team_in_possession_ptr": TEAM_B})) == "b"
    assert restart_side(frame(102, 0, 0, **{"match.team_in_possession_ptr": 0})) is None
    assert restart_side(frame(102, 0, 0, **{"match.team_in_possession_ptr": 0x1234})) is None


def test_corner_like_chaser_idle3() -> None:
    """runs/chaser_idle3.csv frame 1881: out at (400, 49), corner from the right flag."""
    t = RestartTracker()
    assert t.update(1, frame(100, 399.6, 48.9)) is None
    assert t.update(2, frame(101, 401.6, 46.9)) is None
    assert t.update(3, frame(5, 450, 50, **{"match.restart_code": 5})) is None
    poss = {"match.restart_code": 5, "match.team_in_possession_ptr": TEAM_B}
    e = t.update(4, frame(102, 553, 54, **poss))
    assert e is not None
    assert (e.code, e.kind, e.side, e.human_flag) == (5, RestartKind.CORNER, "b", 1)
    assert e.out_at == (401.0, 46.0)
    assert e.spot == (553.0, 54.0)
    assert (e.minute, e.taker_number) == (12, 9)
    assert e.describe() == (
        "12' CORNER (code 5, right) for team B (joystick 1), taker #9 at (553, 54), "
        "play stopped at (401, 46)"
    )
    assert t.update(5, frame(102, 553, 54, **poss)) is None


def test_one_event_per_restart_and_none_mid_stoppage_start() -> None:
    t = RestartTracker()
    assert t.update(1, frame(19, 45, 340)) is None
    e = t.update(2, frame(102, 49, 342, **{"match.restart_code": 19}))
    assert e is not None and e.out_at is None and e.kind is RestartKind.THROW_IN
    assert e.describe().endswith("taker #9 at (49, 342)")
    t.update(3, frame(100, 60, 340))
    t.update(4, frame(101, 600, 30))
    second = t.update(5, frame(102, 553, 54, **{"match.ball_carrier_ptr": 0}))
    assert second is not None
    assert second.out_at == (600.0, 30.0) and second.taker_number is None
    assert second.kind is RestartKind.KEEPER_BALL


def test_keeper_ball_flicker_is_one_restart() -> None:
    """runs/chaser2.csv frames 544-613: 3, 102, 3, 102 without play between."""
    t = RestartTracker()
    t.update(1, frame(100, 313, 679))
    t.update(2, frame(101, 313, 679))
    t.update(3, frame(3, 316, 679))
    assert t.update(4, frame(102, 322, 679)) is not None
    t.update(5, frame(3, 328, 680))
    assert t.update(6, frame(102, 328, 680)) is None
    t.update(7, frame(100, 330, 670))
    t.update(8, frame(101, 330, 670))
    assert t.update(9, frame(102, 330, 670)) is not None


def test_throw_in_codes_name_touchline_and_third() -> None:
    sides = {c: (RESTART_CODES[c].side, RESTART_CODES[c].third) for c in range(15, 21)}
    assert sides[15] == ("left", "back")
    assert sides[17] == ("left", "forward")
    assert sides[19] == ("right", "middle")
    assert sides[20] == ("right", "forward")
    assert RESTART_CODES[17].where() == "left, forward third"
    assert RESTART_CODES[4].where() == "left"
    assert RESTART_CODES[13].where() == ""
