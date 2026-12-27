"""What the policy sees: a match as a fixed list of 100 numbers, mostly in -1..1.

Positions are in the attack frame. The pitch position of the ball and of our
man are scaled so the pitch is -1..1 each way; everyone else is given
relative to the ball, since what matters most is who is near it. Velocities
come from two decisions running, so the policy needs no stacked frames to see
the ball move. ``FEATURE_NAMES`` says what each number is.

Player skills are not here, because they are not mapped in RAM yet.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

from sensi_player.game.match_view import HALF_LENGTH, HALF_WIDTH, Man, MatchView
from sensi_player.game.restarts import RestartKind
from sensi_player.game.state import PLAYERS_PER_TEAM, Point

SPEED_SCALE = 8.0  # pitch units per frame; the fastest shots logged move about this much
HEIGHT_SCALE = 32.0  # pitch units; the highest ball in 507 dumps was at 34
SPACE_SCALE = 100.0  # pitch units; a man this free of opponents counts as fully free
LIMIT = 2.0  # every number is clipped to -2..2, twice the pitch
OFF_PITCH = LIMIT  # where a man who was sent off is shown
FULL_TIME = 90
SCORE_SCALE = 3.0  # goals

FloatArray = npt.NDArray[np.float32]


def _names() -> tuple[str, ...]:
    names = ["ball.x", "ball.y", "ball.height", "ball.vx", "ball.vy"]
    names += ["me.present", "me.x", "me.y", "me.vx", "me.vy", "me.to_ball_x", "me.to_ball_y"]
    names += ["me.keeper", "me.booked"]
    names += ["their_man.present", "their_man.from_ball_x", "their_man.from_ball_y"]
    for team in ("us", "them"):
        names += [f"{team}{i}.from_ball_{axis}" for i in range(PLAYERS_PER_TEAM) for axis in "xy"]
    names += [f"us{i}.space" for i in range(PLAYERS_PER_TEAM)]
    names += [f"us{i}.is_me" for i in range(PLAYERS_PER_TEAM)]
    names += ["touched_last.us", "touched_last.them"]
    names += ["score_difference", "time_left", "men.us", "men.them"]
    names += ["in_play", "restart.ours", "restart.theirs"]
    names += [f"restart.{kind.name.lower()}" for kind in RestartKind]
    return tuple(names)


FEATURE_NAMES = _names()
OBSERVATION_SIZE = len(FEATURE_NAMES)


def space_around(man: Man, opponents: tuple[Man, ...]) -> float:
    """Distance in pitch units from ``man`` to the nearest opponent still on the pitch."""
    if man.sent_off:
        return 0.0
    distances = [man.at.distance(o.at) for o in opponents if not o.sent_off]
    return min(distances, default=SPACE_SCALE)


def _velocity(now: Point, before: Point | None, frames: int) -> tuple[float, float]:
    """Pitch units per frame, scaled; zero when there is nothing to compare with."""
    if before is None or frames <= 0:
        return 0.0, 0.0
    d = now.minus(before)
    return d.x / frames / SPEED_SCALE, d.y / frames / SPEED_SCALE


def _relative(at: Point, ball: Point) -> tuple[float, float]:
    d = at.minus(ball)
    return d.x / HALF_WIDTH, d.y / HALF_LENGTH


def observe(view: MatchView, previous: MatchView | None = None) -> FloatArray:
    """The observation for ``view``; ``previous`` is the decision before, for velocities.

    ``previous`` is ignored across a change of ends, and for our man when the
    game has given us a different one.
    """
    if previous is not None and previous.side != view.side:
        previous = None
    frames = 0 if previous is None else view.frame - previous.frame
    ball = view.ball
    out: list[float] = [ball.x / HALF_WIDTH, ball.y / HALF_LENGTH, view.ball_height / HEIGHT_SCALE]
    out += _velocity(ball, None if previous is None else previous.ball, frames)
    out += _my_man(view, previous, frames)
    if view.their_man is None:
        out += [0.0, 0.0, 0.0]
    else:
        out += [1.0, *_relative(view.them[view.their_man].at, ball)]
    for man in view.us + view.them:
        out += (OFF_PITCH, OFF_PITCH) if man.sent_off else _relative(man.at, ball)
    out += [min(space_around(man, view.them) / SPACE_SCALE, 1.0) for man in view.us]
    out += [float(i == view.my_man) for i in range(PLAYERS_PER_TEAM)]
    out += [float(view.we_touched_last is True), float(view.we_touched_last is False)]
    out += [
        (view.score_us - view.score_them) / SCORE_SCALE,
        1.0 - view.minute / FULL_TIME,
        sum(not m.sent_off for m in view.us) / PLAYERS_PER_TEAM,
        sum(not m.sent_off for m in view.them) / PLAYERS_PER_TEAM,
        float(view.in_play),
        float(view.restart_ours is True),
        float(view.restart_ours is False),
    ]
    out += [float(view.restart is kind) for kind in RestartKind]
    clipped: FloatArray = np.clip(np.asarray(out, dtype=np.float32), -LIMIT, LIMIT)
    return clipped


def _my_man(view: MatchView, previous: MatchView | None, frames: int) -> list[float]:
    if view.my_man is None:
        return [0.0] * 9
    man = view.us[view.my_man]
    same = previous is not None and previous.my_man == view.my_man
    before = previous.us[view.my_man].at if previous is not None and same else None
    to_ball = view.ball.minus(man.at)
    return [
        1.0,
        man.at.x / HALF_WIDTH,
        man.at.y / HALF_LENGTH,
        *_velocity(man.at, before, frames),
        to_ball.x / HALF_WIDTH,
        to_ball.y / HALF_LENGTH,
        float(view.my_man == 0),
        float(man.booked),
    ]
