from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest

from sensi_player.env.lessons import EMPTY_GOAL
from sensi_player.env.rewards import RewardTracker, RewardWeights
from sensi_player.game.match_view import MatchView, ViewBuilder
from sensi_player.game.ram_map import load_ram_map
from sensi_player.game.restarts import RestartKind
from sensi_player.game.state import Point

Rows = Callable[..., dict[str, int]]


@pytest.fixture
def play(match_row: Rows) -> MatchView:
    """Open play, our ball, on the centre spot."""
    view = ViewBuilder(load_ram_map()).build(0, match_row("open_play_second_half"))
    return replace(view, ball=Point(0, 0), we_touched_last=True)


def later(view: MatchView, x: float, y: float, **changes: object) -> MatchView:
    return replace(view, frame=view.frame + 4, ball=Point(x, y), **changes)  # type: ignore[arg-type]


def test_goals(play: MatchView) -> None:
    scored = later(play, 0, 0, score_us=play.score_us + 1)
    assert RewardTracker().score(play, scored) == {"goal": 10}
    conceded = later(play, 0, 0, score_them=play.score_them + 1)
    assert RewardTracker().score(play, conceded) == {"conceded": -10}


def test_moving_the_ball_there_and_back_earns_nothing(play: MatchView) -> None:
    tracker = RewardTracker()
    there = later(play, 0, 10)
    total = sum(tracker.score(play, there).values()) + sum(
        tracker.score(there, later(there, 0, 0)).values()
    )
    assert total == pytest.approx(0)


def test_losing_and_winning_the_ball_cancel_out(play: MatchView) -> None:
    tracker = RewardTracker()
    lost = later(play, 0, 0, we_touched_last=False)
    assert tracker.score(play, lost) == {"possession": -0.5}
    assert tracker.score(lost, later(lost, 0, 0, we_touched_last=True)) == {"possession": 0.5}


def test_passing_between_team_mates_earns_nothing(play: MatchView) -> None:
    assert RewardTracker().score(play, later(play, 40, 0, my_man=5)) == {}


def test_shot_on_target_pays_once(play: MatchView) -> None:
    tracker = RewardTracker()
    a = replace(play, ball=Point(0, 200))
    b = later(a, 0, 220)
    c = later(b, 0, 240)
    assert tracker.score(a, b)["shot_on_target"] == 1
    assert "shot_on_target" not in tracker.score(b, c)


@pytest.mark.parametrize(
    ("x", "y"),
    [
        (20, 220),  # quick, but across: passes well wide of the post
        (0, 204),  # a dribble
    ],
)
def test_not_a_shot_on_target(play: MatchView, x: float, y: float) -> None:
    a = replace(play, ball=Point(0, 200))
    assert "shot_on_target" not in RewardTracker().score(a, later(a, x, y))


def test_ball_placed_for_kick_off_is_not_a_move(play: MatchView) -> None:
    a = replace(play, ball=Point(0, 320))
    b = later(a, 0, 0, phase=0, restart=RestartKind.KICK_OFF)
    assert RewardTracker().score(a, b) == {}


def test_half_time_compares_nothing(play: MatchView) -> None:
    b = later(play, 0, 50, side="b", score_us=5, we_touched_last=False)
    assert RewardTracker().score(play, b) == {}


def test_header_bonus_cannot_be_switched_on_yet() -> None:
    assert RewardWeights().headed_goal_bonus == 0
    with pytest.raises(NotImplementedError):
        RewardWeights(headed_goal_bonus=2)


def test_going_to_the_ball_pays_only_when_asked_and_cancels_out(play: MatchView) -> None:
    far = replace(play, ball=Point(0, -300))
    near = later(far, 0, -300, us=tuple(replace(m, at=Point(0, -290)) for m in play.us))
    assert "near_ball" not in RewardTracker().score(far, near)
    tracker = RewardTracker(RewardWeights(near_ball=0.005))
    there = tracker.score(far, near)["near_ball"]
    back = tracker.score(near, later(near, 0, -300, us=far.us))["near_ball"]
    assert there > 0 and there + back == pytest.approx(0)


def test_kicking_ahead_still_pays_in_lesson_1(play: MatchView) -> None:
    """If leaving the man behind cost more than going forward pays, it would never shoot."""
    weights = EMPTY_GOAL.weights
    assert weights.near_ball < weights.ball_forward
