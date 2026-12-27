from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import numpy as np

from sensi_player.env.observation import (
    FEATURE_NAMES,
    LIMIT,
    OBSERVATION_SIZE,
    observe,
    space_around,
)
from sensi_player.game.match_view import Man, MatchView, ViewBuilder
from sensi_player.game.ram_map import load_ram_map
from sensi_player.game.state import Point

Rows = Callable[..., dict[str, int]]


def build(values: dict[str, int], frame: int = 0) -> MatchView:
    return ViewBuilder(load_ram_map()).build(frame, values)


def named(view: MatchView, previous: MatchView | None = None) -> dict[str, float]:
    return dict(zip(FEATURE_NAMES, observe(view, previous).tolist(), strict=True))


def man(x: float, y: float, sent_off: bool = False) -> Man:
    return Man(at=Point(x, y), booked=False, sent_off=sent_off)


def test_size_type_and_range(match_row: Rows) -> None:
    for name in ("kickoff", "open_play_second_half", "two_sent_off", "their_free_kick"):
        obs = observe(build(match_row(name)))
        assert obs.shape == (OBSERVATION_SIZE,) and obs.dtype == np.float32
        assert np.abs(obs).max() <= LIMIT
    assert OBSERVATION_SIZE == 100 and len(set(FEATURE_NAMES)) == 100


def test_space_is_the_distance_to_the_nearest_opponent() -> None:
    them = (man(30, 40), man(3, 4, sent_off=True), man(-100, 0))
    assert space_around(man(0, 0), them) == 50
    assert space_around(man(0, 0, sent_off=True), them) == 0


def test_every_team_mate_gets_his_space(match_row: Rows) -> None:
    view = build(match_row("open_play_second_half"))
    seen = named(view)
    for i, mate in enumerate(view.us):
        nearest = min(mate.at.distance(o.at) for o in view.them)
        assert np.isclose(seen[f"us{i}.space"], min(nearest / 100, 1), atol=1e-6)


def test_velocity_needs_a_comparable_decision_before(match_row: Rows) -> None:
    row = match_row("open_play_second_half")
    now = build(row, frame=8)
    before = build({**row, "ball.y": row["ball.y"] - 32}, frame=4)
    # 32 units in 4 frames is the full speed scale; down the screen is forward for A.
    assert named(now, before)["ball.vy"] == 1.0
    assert named(now)["ball.vy"] == 0.0
    assert named(now, replace(before, side="b"))["ball.vy"] == 0.0


def test_my_man(match_row: Rows) -> None:
    seen = named(build(match_row("open_play_second_half")))
    assert seen["me.present"] == 1 and seen["us3.is_me"] == 1 and seen["me.keeper"] == 0
    assert named(build(match_row("two_sent_off")))["me.present"] == 0


def test_controlled_keeper_is_marked(match_row: Rows) -> None:
    row = match_row("open_play_second_half")
    row["team_a.controlled_player_ptr"] = row["team_a.first_player_ptr"]
    seen = named(build(row))
    assert seen["me.keeper"] == 1 and seen["us0.is_me"] == 1


def test_sent_off_men_are_shown_off_the_pitch(match_row: Rows) -> None:
    seen = named(build(match_row("two_sent_off")))
    assert seen["us2.from_ball_x"] == LIMIT and seen["us2.space"] == 0
    assert np.isclose(seen["men.us"], 9 / 11)


def test_restart_is_named(match_row: Rows) -> None:
    seen = named(build(match_row("their_free_kick")))
    assert seen["restart.free_kick"] == 1 and seen["restart.theirs"] == 1
    assert seen["in_play"] == 0
