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

from sensi_player.game.clock import game_minute
from sensi_player.game.restarts import (
    PLAY_PHASE,
    READY_PHASE,
    RestartKind,
    is_stoppage,
    restart_kind,
    restart_side,
)

__all__ = [
    "PLAY_PHASE",
    "GameState",
    "Point",
    "build_state",
    "game_minute",
    "human_side",
    "our_score",
]

PLAYERS_PER_TEAM = 11
SENT_OFF = -1  # playerNN.cards once a man is off; his record stays in the table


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
    restart: RestartKind | None = None  # while play is stopped: what restart comes next
    restart_ours: bool | None = None  # during phase 102: True if we take it; None if unknown
    opponents: tuple[Point, ...] = ()  # their outfield players; empty if not sampled
    their_man: Point | None = None  # the outfield player their side controls; None if none
    teammates: tuple[Point, ...] = ()  # our outfield players without me; empty if not sampled

    @property
    def in_play(self) -> bool:
        return self.phase == PLAY_PHASE

    @property
    def restart_ready(self) -> bool:
        """The restart is set up and the game waits for the taker to play the ball.

        The taker is then ``carrier_record``.
        """
        return self.phase == READY_PHASE

    @property
    def i_have_ball(self) -> bool:
        return self.my_record is not None and self.my_record == self.carrier_record


def human_side(values: Mapping[str, int]) -> str:
    """The team block ("a" or "b") our joystick, port 1, drives.

    The flag looks like a controller number: 1 for port 1, 2 for the second
    joystick, 0 for the computer. With two human teams, port 1 is ours. Ask
    on every sample, because the flags swap blocks at half time.
    """
    a, b = values["team_a.human_flag"], values["team_b.human_flag"]
    if a == 1 and b != 1:
        return "a"
    if b == 1 and a != 1:
        return "b"
    if bool(a) == bool(b):
        raise RuntimeError(f"cannot tell our team: human flags a={a} b={b}")
    return "a" if a else "b"


def our_score(values: Mapping[str, int], side: str) -> tuple[int, int]:
    """Goals as (us, them) when we play as team block ``side``.

    The two scores belong to the clubs, not to the team blocks: score.team_a
    is the club in the first half of the player table, and it stays there when
    the clubs swap blocks at half time (docs/ram_notes.md, 27 Dec 2026).
    Without the player pointers, assume block A holds the first club.
    """
    them = "b" if side == "a" else "a"
    ours = values.get(f"team_{side}.first_player_ptr")
    theirs = values.get(f"team_{them}.first_player_ptr")
    first = side == "a" if ours is None or theirs is None else ours < theirs
    a, b = values["score.team_a"], values["score.team_b"]
    return (a, b) if first else (b, a)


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
    score_us, score_them = our_score(values, human_side)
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
        score_us=score_us,
        score_them=score_them,
        minute=game_minute(values),
        restart=_restart(values),
        restart_ours=_restart_ours(values, human_side),
        their_man=_their_man(values, them, table_base, record_size),
        opponents=_outfield(values, my_record, ours=False),
        teammates=_outfield(values, my_record, ours=True),
    )


def _restart(values: Mapping[str, int]) -> RestartKind | None:
    """Kind of the coming restart, read from the reason code while play is stopped.

    During the reason phase the phase itself is the code; during 102 only
    ``match.restart_code`` still holds it.
    """
    phase = values["match.phase"]
    if not is_stoppage(phase):
        return None
    code = values.get("match.restart_code", phase) if phase == READY_PHASE else phase
    return restart_kind(code)


def _restart_ours(values: Mapping[str, int], human_side: str) -> bool | None:
    """Whether our team takes the restart, known only once it is ready (102).

    Before that the possession pointer can still name the team that last
    touched the ball (runs/probe_m4.csv).
    """
    if values["match.phase"] != READY_PHASE:
        return None
    side = restart_side(values)
    return None if side is None else side == human_side


def _own_keeper(values: Mapping[str, int], my_record: int | None) -> Point | None:
    """Our keeper: first record of whichever half of the table our player is in."""
    if my_record is None:
        return None
    k = 0 if my_record < PLAYERS_PER_TEAM else PLAYERS_PER_TEAM
    name = f"player{k:02d}"
    if f"{name}.x" not in values:
        return None
    return Point(values[f"{name}.x"], values[f"{name}.y"])


def _their_man(
    values: Mapping[str, int], them: str, table_base: int, record_size: int
) -> Point | None:
    """The computer controls one man at a time too, through the same pointer as ours."""
    ptr = values.get(f"team_{them}.controlled_player_ptr", 0)
    record = _record_index(ptr, table_base, record_size)
    if record is None or record % PLAYERS_PER_TEAM == 0 or f"team_{them}.ctrl_x" not in values:
        return None
    return Point(_fixed(values, f"team_{them}.ctrl_x"), _fixed(values, f"team_{them}.ctrl_y"))


def _outfield(values: Mapping[str, int], my_record: int | None, ours: bool) -> tuple[Point, ...]:
    """Outfield players in our player's half of the table, without him, or in the other half.

    Leaves out men who were sent off: their records stay, with a position off
    to the side.
    """
    if my_record is None:
        return ()
    keeper = 0 if (my_record < PLAYERS_PER_TEAM) == ours else PLAYERS_PER_TEAM
    records = range(keeper + 1, keeper + PLAYERS_PER_TEAM)
    names = [f"player{k:02d}" for k in records if k != my_record]
    names = [n for n in names if values.get(f"{n}.cards") != SENT_OFF]
    return tuple(Point(values[f"{n}.x"], values[f"{n}.y"]) for n in names if f"{n}.x" in values)
