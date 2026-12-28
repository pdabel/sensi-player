from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from sensi_player.env.passes import PassCounter
from sensi_player.game.match_view import MatchView, ViewBuilder
from sensi_player.game.ram_map import load_ram_map
from sensi_player.game.restarts import READY_PHASE
from sensi_player.game.state import Point

Rows = Callable[..., dict[str, int]]


def touch(view: MatchView, man: int | None, y: float, feet: bool = True) -> MatchView:
    """``man`` of ours, or one of theirs, touched it last; the ball is at height y."""
    ball = Point(0.0, y)
    us = list(view.us)
    if man is not None:
        us[man] = replace(us[man], at=ball if feet else Point(0.0, y - 100))
    return replace(view, ball=ball, us=tuple(us), our_last_toucher=man)


def count(views: list[MatchView]) -> int:
    counter = PassCounter()
    for view in views:
        counter.see(view)
    return counter.forward


def test_counts_only_forward_passes_that_reach_a_team_mate(match_row: Rows) -> None:
    v = ViewBuilder(load_ram_map()).build(0, match_row("open_play_second_half"))
    v = replace(v, phase=100)
    # He runs with it to 50 and lets go; another man gets it at 100.
    run_and_pass = [touch(v, 5, 0), touch(v, 5, 50), touch(v, 5, 80, feet=False), touch(v, 9, 100)]
    assert count(run_and_pass) == 1
    assert count([touch(v, 5, 0), touch(v, 9, 20)]) == 0  # too short
    assert count([touch(v, 5, 100), touch(v, 9, 0)]) == 0  # back
    assert count([touch(v, 5, 0), touch(v, None, 50), touch(v, 9, 100)]) == 0  # theirs between
    kicked_off = replace(touch(v, 5, 0), phase=READY_PHASE)
    assert count([touch(v, 4, 0), kicked_off, touch(v, 9, 100)]) == 0


def test_the_last_toucher_is_named_in_the_view(match_row: Rows) -> None:
    ram = load_ram_map()
    assert ram.player_base is not None
    row = match_row("open_play_second_half")
    builder = ViewBuilder(ram)
    view = builder.build(0, row)
    at = row[f"team_{view.side}.first_player_ptr"] + 3 * ram.player_record_size
    assert builder.build(0, {**row, "match.ball_carrier_ptr": at}).our_last_toucher == 3
    their = "b" if view.side == "a" else "a"
    theirs = row[f"team_{their}.first_player_ptr"]
    assert builder.build(0, {**row, "match.ball_carrier_ptr": theirs}).our_last_toucher is None
