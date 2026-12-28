"""The whole match as our team sees it, for learning from.

``GameState`` holds what a hand-coded bot needs, in the game's own pitch
coordinates. A policy sees all 22 players, and it should not have to learn
the same play twice because the teams change ends. So a ``MatchView`` turns
the pitch: our team always attacks towards +y, whichever end that is.

Attack frame: pitch units with the origin on the centre spot, x growing to
our right as we face the goal we attack, y growing towards that goal.

Directions come from the team blocks: block A attacks the bottom goal and
block B the top one, and the clubs swap blocks at half time (507 RAM dumps,
docs/ram_notes.md, 27 Dec 2026).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from sensi_player.game.clock import game_minute
from sensi_player.game.ram_map import RamField, RamMap
from sensi_player.game.restarts import (
    PLAY_PHASE,
    READY_PHASE,
    RestartKind,
    is_stoppage,
    restart_kind,
    restart_side,
)
from sensi_player.game.state import PLAYERS_PER_TEAM, SENT_OFF, Point, human_side, our_score

PITCH_CENTRE = Point(304.0, 369.0)  # where every kick-off is taken from
HALF_WIDTH = 256.0  # centre to touchline: throw-ins are taken near x 49 and 558
HALF_LENGTH = 320.0  # centre to goal line: the referee uses y 49 and 689
GOAL_HALF_WIDTH = 36.0  # goal record x 268 to its centre at x 304

_BLOCK_FIELDS = (
    "human_flag",
    "opposing_team_ptr",
    "controlled_player_ptr",
    "first_player_ptr",
)
_FIELDS = (
    "match.phase",
    "match.restart_code",
    "match.team_in_possession_ptr",
    "match.ball_carrier_ptr",
    "match.clock_tens",
    "match.clock_units",
    "score.team_a",
    "score.team_b",
    "ball.x",
    "ball.x_frac",
    "ball.y",
    "ball.y_frac",
    "ball.z",
    "ball.z_frac",
    *(f"team_{side}.{key}" for side in "ab" for key in _BLOCK_FIELDS),
    *(f"player{k:02d}.{key}" for k in range(2 * PLAYERS_PER_TEAM) for key in ("x", "y", "cards")),
)


def view_fields(ram_map: RamMap) -> list[RamField]:
    """Every RAM value ``build_view`` reads, for the watch list."""
    return ram_map.select(list(_FIELDS))


@dataclass(frozen=True)
class Man:
    """One player, in the attack frame. ``at`` means nothing once he is sent off."""

    at: Point
    booked: bool
    sent_off: bool


@dataclass(frozen=True)
class MatchView:
    """One sampled frame of a match from our side. Points are in the attack frame."""

    frame: int
    side: str  # our team block, "a" or "b"; changes at half time
    phase: int
    minute: int  # match clock, 0..90
    score_us: int
    score_them: int
    ball: Point
    ball_height: float  # pitch units above the ground
    us: tuple[Man, ...]  # eleven men, keeper first
    them: tuple[Man, ...]
    my_man: int | None  # index in ``us`` of the man our joystick moves; 0 = keeper
    their_man: int | None
    we_touched_last: bool | None  # None before anyone has touched the ball
    restart: RestartKind | None  # while play is stopped: the restart being set up
    restart_ours: bool | None  # who takes it, once it is ready (phase 102)
    our_last_toucher: int | None = None  # index in ``us``; None if it was one of theirs

    @property
    def in_play(self) -> bool:
        return self.phase == PLAY_PHASE


def to_attack_frame(p: Point, side: str) -> Point:
    """Turn a pitch position to the attack frame of the team in block ``side``.

    A half turn, not a mirror, so left stays left as that team sees it.
    """
    dx, dy = p.x - PITCH_CENTRE.x, p.y - PITCH_CENTRE.y
    return Point(-dx, dy) if side == "a" else Point(dx, -dy)


def from_attack_frame(p: Point, side: str) -> Point:
    """The pitch position of a point in the attack frame; undoes ``to_attack_frame``."""
    dx, dy = (-p.x, p.y) if side == "a" else (p.x, -p.y)
    return Point(PITCH_CENTRE.x + dx, PITCH_CENTRE.y + dy)


def _fixed(values: Mapping[str, int], name: str) -> float:
    return values[name] + (values[f"{name}_frac"] % 65536) / 65536


class ViewBuilder:
    """Builds ``MatchView`` objects from sampled rows of one RAM map."""

    def __init__(self, ram_map: RamMap) -> None:
        if ram_map.player_base is None or ram_map.player_record_size <= 0:
            raise ValueError("RAM map has no player table")
        self._base = ram_map.player_base
        self._size = ram_map.player_record_size

    def build(self, frame: int, values: Mapping[str, int]) -> MatchView:
        side = human_side(values)
        other = "b" if side == "a" else "a"
        ours, theirs = self._first_record(values, side), self._first_record(values, other)
        phase = values["match.phase"]
        carrier = self._record(values["match.ball_carrier_ptr"])
        minute = game_minute(values)
        score_us, score_them = our_score(values, side)
        return MatchView(
            frame=frame,
            side=side,
            phase=phase,
            minute=0 if minute is None else minute,
            score_us=score_us,
            score_them=score_them,
            ball=to_attack_frame(Point(_fixed(values, "ball.x"), _fixed(values, "ball.y")), side),
            ball_height=_fixed(values, "ball.z"),
            us=_eleven(values, ours, side),
            them=_eleven(values, theirs, side),
            my_man=self._controlled(values, side, ours),
            their_man=self._controlled(values, other, theirs),
            we_touched_last=None if carrier is None else _in_team(carrier, ours),
            restart=_restart(values, phase),
            restart_ours=_restart_ours(values, phase, side),
            our_last_toucher=(
                carrier - ours if carrier is not None and _in_team(carrier, ours) else None
            ),
        )

    def their_records(self, values: Mapping[str, int]) -> range:
        """Where the other team's eleven are in the player table, keeper first."""
        other = "b" if human_side(values) == "a" else "a"
        first = self._first_record(values, other)
        return range(first, first + PLAYERS_PER_TEAM)

    def _record(self, ptr: int) -> int | None:
        """Index 0..21 in the player table, or None for null or anything else."""
        k, rem = divmod(ptr - self._base, self._size)
        return k if rem == 0 and 0 <= k < 2 * PLAYERS_PER_TEAM else None

    def _first_record(self, values: Mapping[str, int], side: str) -> int:
        first = self._record(values[f"team_{side}.first_player_ptr"])
        if first not in (0, PLAYERS_PER_TEAM):
            raise ValueError(f"team {side} has no players: is a match running?")
        return first

    def _controlled(self, values: Mapping[str, int], side: str, first: int) -> int | None:
        k = self._record(values[f"team_{side}.controlled_player_ptr"])
        return k - first if k is not None and _in_team(k, first) else None


def _in_team(record: int, first: int) -> bool:
    return first <= record < first + PLAYERS_PER_TEAM


def _eleven(values: Mapping[str, int], first: int, side: str) -> tuple[Man, ...]:
    men = []
    for k in range(first, first + PLAYERS_PER_TEAM):
        name = f"player{k:02d}"
        card = values[f"{name}.cards"]
        at = to_attack_frame(Point(values[f"{name}.x"], values[f"{name}.y"]), side)
        men.append(Man(at=at, booked=card > 0, sent_off=card == SENT_OFF))
    return tuple(men)


def _restart(values: Mapping[str, int], phase: int) -> RestartKind | None:
    if not is_stoppage(phase):
        return None
    return restart_kind(values["match.restart_code"] if phase == READY_PHASE else phase)


def _restart_ours(values: Mapping[str, int], phase: int, side: str) -> bool | None:
    if phase != READY_PHASE:
        return None
    taking = restart_side(values)
    return None if taking is None else taking == side
