"""Typed match state built from one sampled row of RAM values.

Everything downstream (bots, later the gym environment) reads the match
through ``GameState`` rather than raw field names, so a RAM map correction
changes this module only. Field names come from ``configs/ram_map.yaml`` as
flattened by ``game.ram_map``; no address appears here.

Coordinates are pitch units (one pixel of the 1:1 pitch graphics) with y
growing towards the goal at the bottom of the pitch, as stored by the game.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

PLAYERS_PER_TEAM = 11
PLAY_PHASE = 100  # ball in play; see docs/ram_notes.md


@dataclass(frozen=True)
class Point:
    """A position in pitch units."""

    x: float
    y: float

    def minus(self, other: Point) -> Point:
        return Point(self.x - other.x, self.y - other.y)

    def distance(self, other: Point) -> float:
        d = self.minus(other)
        return float((d.x * d.x + d.y * d.y) ** 0.5)


@dataclass(frozen=True)
class GameState:
    """What the hand-coded bot needs from one 50 Hz frame."""

    frame: int
    phase: int
    ball: Point
    me: Point | None  # our controlled player; None when the game gives us none
    my_record: int | None  # index 0..21 in the player table
    carrier_record: int | None  # last player to touch the ball
    attack_goal: Point  # the goal we shoot at
    own_goal: Point
    score_us: int
    score_them: int
    minute: int | None = None  # game minutes on the match clock, 0..90; None if not sampled

    @property
    def in_play(self) -> bool:
        return self.phase == PLAY_PHASE

    @property
    def i_have_ball(self) -> bool:
        return self.my_record is not None and self.my_record == self.carrier_record


def _fixed(values: Mapping[str, int], name: str) -> float:
    """A 16.16 value from ``name`` and ``name_frac`` if the frac was sampled."""
    frac = values.get(f"{name}_frac")
    return values[name] + (frac % 65536) / 65536 if frac is not None else float(values[name])


def _record_index(ptr: int, base: int, record_size: int) -> int | None:
    if ptr == 0:
        return None
    k, rem = divmod(ptr - base, record_size)
    return k if rem == 0 and 0 <= k < 2 * PLAYERS_PER_TEAM else None


GOAL_CENTRE_DX = 36
"""Pitch units from a goal record's x to the goal mouth's centre.

The goal records sit at x 268, but goal kicks are taken from x 244 and 364
and the kick-off carrier stood at x 305, so the pitch centre line is near
x 304. Shots aimed at x 268 all went wide of the left post
(``runs/chaser_idle.csv``). Not yet checked against the screen.
"""


def build_state(
    frame: int,
    values: Mapping[str, int],
    human_side: str,
    table_base: int,
    record_size: int,
) -> GameState:
    """Read a ``GameState`` from sampled values.

    ``human_side`` is "a" or "b", the team block our joystick drives. Which
    goal we attack is worked out from where our own keeper stands, since
    teams change ends at half time.
    """
    if human_side not in ("a", "b"):
        raise ValueError("human_side must be 'a' or 'b'")
    them = "b" if human_side == "a" else "a"
    my_ptr = values[f"team_{human_side}.controlled_player_ptr"]
    my_record = _record_index(my_ptr, table_base, record_size)
    me = None
    if my_record is not None:
        me = Point(
            _fixed(values, f"team_{human_side}.ctrl_x"),
            _fixed(values, f"team_{human_side}.ctrl_y"),
        )
    top = Point(values["goal_top.x"] + GOAL_CENTRE_DX, values["goal_top.y"])
    bottom = Point(values["goal_bottom.x"] + GOAL_CENTRE_DX, values["goal_bottom.y"])
    keeper = _own_keeper(values, my_record)
    own_goal = top if keeper is None or keeper.distance(top) < keeper.distance(bottom) else bottom
    return GameState(
        frame=frame,
        phase=values["match.phase"],
        ball=Point(_fixed(values, "ball.x"), _fixed(values, "ball.y")),
        me=me,
        my_record=my_record,
        carrier_record=_record_index(values["match.ball_carrier_ptr"], table_base, record_size),
        attack_goal=bottom if own_goal is top else top,
        own_goal=own_goal,
        score_us=values[f"score.team_{human_side}"],
        score_them=values[f"score.team_{them}"],
        minute=game_minute(values),
    )


def game_minute(values: Mapping[str, int]) -> int | None:
    """The match clock in game minutes.

    The game keeps the minute as two decimal digits in separate bytes, ready
    to draw, rather than as one number (docs/ram_notes.md, 19 Dec 2026).
    """
    tens, units = values.get("match.clock_tens"), values.get("match.clock_units")
    if tens is None or units is None:
        return None
    return 10 * tens + units


def _own_keeper(values: Mapping[str, int], my_record: int | None) -> Point | None:
    """Our keeper: first record of whichever half of the table our player is in."""
    if my_record is None:
        return None
    k = 0 if my_record < PLAYERS_PER_TEAM else PLAYERS_PER_TEAM
    name = f"player{k:02d}"
    if f"{name}.x" not in values:
        return None
    return Point(values[f"{name}.x"], values[f"{name}.y"])
