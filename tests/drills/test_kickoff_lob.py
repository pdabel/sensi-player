from __future__ import annotations

import pytest

from sensi_player.bridge.joystick import NEUTRAL, Joystick
from sensi_player.drills import kickoff_lob as kl

GEO = kl.Geometry(player_base=0xC1BEE2, record_size=98)
KICKER = 0xC1BEE2 + 98 * 10
KEEPER_B = 0xC1BEE2 + 98 * 11


def frame(
    phase: int = 100,
    score: int = 0,
    carrier: int = KICKER,
    ball: tuple[int, int] = (304, 373),
    lift: int = 0,
    sub: int = 0,
) -> dict[str, int]:
    return {
        "match.phase": phase,
        "match.sub_state": sub,
        "match.ball_carrier_ptr": carrier,
        "score.team_a": score,
        "score.team_b": 0,
        "ball.x": ball[0],
        "ball.y": ball[1],
        "ball_shadow.x": ball[0],
        "ball_shadow.y": ball[1] + lift,
        "input.fire_power_counter": 0,
    }


def test_relative_directions_flip_when_attacking_down() -> None:
    assert kl.stick_for("FL", attack_up=True) == Joystick(up=True, left=True)
    assert kl.stick_for("FL", attack_up=False) == Joystick(down=True, right=True)
    assert kl.stick_for("B", attack_up=True, fire=True) == Joystick(down=True, fire=True)
    assert kl.stick_for(kl.NONE, attack_up=True) == NEUTRAL


def test_steps_follow_the_recipe() -> None:
    r = kl.Recipe("F", hold=4, after="BR", delay=2, length=8, pre_aim=3, wait=5)
    up = Joystick(up=True)
    assert kl.steps(r, lead_in=100, attack_up=True) == [
        (NEUTRAL, 105),
        (up, 3),
        (Joystick(up=True, fire=True), 4),
        (NEUTRAL, 2),
        (Joystick(down=True, right=True), 8),
        (NEUTRAL, 1),
    ]
    assert r.press_frame() == 8


def test_grid_lists_no_aftertouch_once_per_aim_and_hold() -> None:
    g = kl.grid(["F", "FL"], [1, 3], ["B", kl.NONE], [0, 5], [4, 8, 16])
    assert len(g) == 2 * 2 * (2 * 3 + 1)
    assert len({r.key() for r in g}) == len(g)


def test_recipe_refuses_nonsense() -> None:
    with pytest.raises(ValueError):
        kl.Recipe("UP", 1, kl.NONE, 0, 0)
    with pytest.raises(ValueError):
        kl.Recipe("F", 0, kl.NONE, 0, 0)
    with pytest.raises(ValueError):
        kl.Recipe("F", 1, "B", 0, 0)


def test_describe_gives_frames_and_milliseconds() -> None:
    r = kl.Recipe("FL", hold=2, after="B", delay=0, length=10, pre_aim=3)
    assert kl.describe(r, attack_up=False) == [
        "frames 0-2 (60 ms): down-right",
        "frames 3-4 (40 ms): down-right + fire",
        "frames 5-14 (200 ms): up",
        "frame 15 on: let go",
    ]


def test_player_index_and_side() -> None:
    assert kl.player_index(KEEPER_B, GEO) == 11
    assert kl.player_index(0, GEO) == -1
    assert kl.player_index(KEEPER_B + 2, GEO) == -1
    assert kl.player_index(0xFF000000 | KICKER, GEO) == 10
    assert kl.our_side({"team_a.human_flag": 0, "team_b.human_flag": 1}) == "b"
    with pytest.raises(ValueError):
        kl.our_side({"team_a.human_flag": 0, "team_b.human_flag": 0})
    assert kl.attacks_up({"player00.y": 690, "ball.y": 373}, "a")
    assert not kl.attacks_up({"player11.y": 60, "ball.y": 373}, "b")


def test_judge_scores_a_clean_lob() -> None:
    j = kl.Judge(press=50, geo=GEO, side="a")
    assert not j.feed(10, frame(phase=102))
    assert not j.feed(52, frame())
    assert not j.feed(60, frame(carrier=0, ball=(330, 250), lift=40))
    assert not j.feed(140, frame(carrier=0, ball=(330, 60), lift=10))
    assert j.feed(150, frame(phase=101, score=1, carrier=0, sub=0))
    o = j.outcome
    assert (o.result, o.kicked_at, o.ended_at, o.max_lift, o.touches) == ("goal", 52, 150, 40, [])
    assert o.corner_offset(GEO) == 26


def test_judge_notes_the_keeper_and_a_dead_ball() -> None:
    j = kl.Judge(press=50, geo=GEO, side="a")
    j.feed(50, frame())
    j.feed(90, frame(carrier=KEEPER_B))
    assert j.feed(95, frame(phase=102, carrier=KEEPER_B, sub=3))
    assert (j.outcome.result, j.outcome.touches, j.outcome.restart_code) == ("stopped", [11], 3)


def test_judge_gives_up_without_a_kick_or_an_end() -> None:
    j = kl.Judge(press=50, geo=GEO, side="a")
    assert not j.feed(50 + kl.KICK_GRACE, frame(phase=102))
    assert j.feed(51 + kl.KICK_GRACE, frame(phase=102))
    assert j.outcome.result == "no_kick"
    j = kl.Judge(press=0, geo=GEO, side="a")
    j.feed(0, frame())
    assert j.feed(kl.MAX_FLIGHT + 1, frame())
    assert j.outcome.result == "timeout"


def outcome(goal: bool) -> kl.Outcome:
    return kl.Outcome(result="goal" if goal else "stopped")


def test_rank_puts_forgiving_clean_goals_first() -> None:
    axes = {"hold": [1, 2, 3], "delay": [0], "length": [4, 8]}
    results = {}
    for hold in (1, 2, 3):
        for length in (4, 8):
            r = kl.Recipe("F", hold, "B", 0, length)
            results[r.key()] = (r, outcome(goal=(hold, length) != (3, 8)))
    lonely = kl.Recipe("FL", 1, "B", 0, 4)
    results[lonely.key()] = (lonely, outcome(goal=True))
    touched = kl.Recipe("FR", 2, "B", 0, 4)
    results[touched.key()] = (
        touched,
        kl.Outcome(result="goal", touches=[11], opponent_touched=True),
    )
    ranked = kl.rank(results, axes)
    assert ranked[0].recipe == kl.Recipe("F", 2, "B", 0, 4)
    assert ranked[0].forgiveness == 1.0
    assert ranked[-1].recipe == touched
    assert [r.recipe for r in ranked if r.neighbours_tried == 0] == [lonely, touched]


def test_rows_round_trip() -> None:
    r = kl.Recipe("FR", 5, "BL", 3, 16, wait=10, pass_dir="L", gap=20)
    o = kl.Outcome("goal", 52, 150, 0, 40, 330, 60, [11, 3], True, 7)
    row = kl.to_row(r, o, dropped=2)
    assert row["clean"] == "0" and row["dropped"] == "2" and row["pass_dir"] == "L"
    assert kl.from_row(row) == (r, o)


def test_parsing_lists() -> None:
    assert kl.parse_list("1, 2,,3") == [1, 2, 3]
    assert kl.parse_dirs("f,bl,-", allow_none=True) == ["F", "BL", "-"]
    with pytest.raises(ValueError):
        kl.parse_dirs("-", allow_none=False)


def test_our_kick_off_needs_line_up_code_and_team() -> None:
    v = {"match.phase": 102, "match.sub_state": 0, "match.team_in_possession_ptr": 0xC0F7C2}
    assert kl.our_kick_off(v, 0xC0F7C2)
    assert not kl.our_kick_off(v, 0xC0F83C)
    assert not kl.our_kick_off({**v, "match.sub_state": 3}, 0xC0F7C2)
    assert not kl.our_kick_off({**v, "match.phase": 100}, 0xC0F7C2)


def test_kick_off_pass_comes_before_the_shot() -> None:
    r = kl.Recipe("F", hold=2, after=kl.NONE, delay=0, length=0, pass_dir="L", gap=15)
    assert kl.steps(r, lead_in=10, attack_up=False) == [
        (NEUTRAL, 10),
        (Joystick(right=True), 3),
        (Joystick(right=True, fire=True), kl.PASS_HOLD),
        (NEUTRAL, 15),
        (Joystick(down=True), 3),
        (Joystick(down=True, fire=True), 2),
        (NEUTRAL, 1),
    ]
    assert r.press_frame() == 3
    assert r.key().endswith("_passL15")
    g = kl.grid(["F"], [2], [kl.NONE], [0], [4], passes=["-", "L"], gaps=[10, 20])
    assert [(x.pass_dir, x.gap) for x in g] == [("-", 0), ("L", 10), ("L", 20)]


def test_a_team_mate_receiving_is_still_clean() -> None:
    j = kl.Judge(press=0, geo=GEO, side="a")
    j.feed(0, frame())
    j.feed(10, frame(carrier=0xC1BEE2 + 98 * 9))
    assert j.feed(80, frame(phase=101, score=1, carrier=0))
    assert j.outcome.touches == [9] and j.outcome.clean
    j = kl.Judge(press=0, geo=GEO, side="b")
    j.feed(0, frame(carrier=0xC1BEE2 + 98 * 20))
    j.feed(10, frame(carrier=0xC1BEE2 + 98 * 2))
    assert j.outcome.opponent_touched
