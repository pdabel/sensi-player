"""What restart the game is setting up, who takes it, and from where.

When play stops, the match phase switches from 100 (ball in play) to a code
that names the reason, holds it while the players walk to their places, then
reads 102 until the taker plays the ball. The same code is copied to
``match.restart_code``, which keeps it through 102, so a reader that joins
during 102 still knows what kind of restart it is.

The codes below come from Paul's recorded runs (docs/ram_notes.md, 16-27 Dec
2026): where the ball went out and where it was put back. "Left" and "right"
are as the taking team sees it, facing the goal it attacks, so the same code
sits at low pitch x at one end and high x at the other. Paul checked the
named codes against the screen with scripts/restart_log.py on 27 Dec 2026.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum

from sensi_player.game.clock import game_minute

PLAY_PHASE = 100
STOPPING_PHASE = 101  # a frame or two as play stops; also all of half time
READY_PHASE = 102  # restart set up, waiting for the taker
CARRIER_PTR = "match.ball_carrier_ptr"


class RestartKind(Enum):
    KICK_OFF = "kick-off"
    GOAL_KICK = "goal kick"
    CORNER = "corner"
    THROW_IN = "throw-in"
    FREE_KICK = "free kick"
    KEEPER_BALL = "keeper's ball"
    PENALTY = "penalty"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class RestartCode:
    """What one code means.

    ``side`` and ``third`` are as the taking team sees it, facing the goal it
    attacks: "left" or "right", and "back", "middle" or "forward" for the
    third of the pitch. None where the code does not say.
    """

    kind: RestartKind
    note: str
    side: str | None = None
    third: str | None = None

    def where(self) -> str:
        """``side`` and ``third`` in words, e.g. "left, forward third"; "" if neither."""
        parts = [self.side or "", f"{self.third} third" if self.third else ""]
        return ", ".join(p for p in parts if p)


RESTART_CODES: Mapping[int, RestartCode] = {
    0: RestartCode(RestartKind.KICK_OFF, "after a goal, at half time, or the first kick-off"),
    1: RestartCode(RestartKind.GOAL_KICK, "taken from the left of the goal area", "left"),
    2: RestartCode(RestartKind.GOAL_KICK, "taken from the right of the goal area", "right"),
    3: RestartCode(RestartKind.KEEPER_BALL, "keeper caught or picked up the ball"),
    4: RestartCode(RestartKind.CORNER, "from the left flag", "left"),
    5: RestartCode(RestartKind.CORNER, "from the right flag", "right"),
    # Free kicks near the goal attacked get their own codes; which spot gets which is open.
    7: RestartCode(RestartKind.FREE_KICK, "foul near the goal attacked, twice with a yellow card"),
    8: RestartCode(RestartKind.FREE_KICK, "foul 150 to 200 units from the goal attacked"),
    10: RestartCode(
        RestartKind.FREE_KICK, "foul about 190 units from the goal attacked, seen once"
    ),
    11: RestartCode(RestartKind.FREE_KICK, "foul near the goal attacked, on its right"),
    12: RestartCode(RestartKind.FREE_KICK, "foul near the goal attacked, far to its right"),
    13: RestartCode(RestartKind.FREE_KICK, "foul; a yellow card shows as 13 too"),
    14: RestartCode(RestartKind.PENALTY, "Paul saw it on screen, 27 Dec 2026"),
    # Throw-ins: one code per touchline and third.
    15: RestartCode(RestartKind.THROW_IN, "taken near the taker's own corner flag", "left", "back"),
    16: RestartCode(RestartKind.THROW_IN, "seen on screen by Paul", "left", "middle"),
    17: RestartCode(RestartKind.THROW_IN, "seen on screen by Paul", "left", "forward"),
    18: RestartCode(RestartKind.THROW_IN, "", "right", "back"),
    19: RestartCode(RestartKind.THROW_IN, "", "right", "middle"),
    20: RestartCode(RestartKind.THROW_IN, "", "right", "forward"),
    24: RestartCode(RestartKind.UNKNOWN, "restart code only, with phase 101: end of half?"),
    26: RestartCode(RestartKind.UNKNOWN, "followed 24 after 200 frames, phase still 101"),
}
"""Cards have no code here: a carded foul reads the same as any other. The
booked player's record holds the card (playerNN.cards)."""


def restart_kind(code: int) -> RestartKind:
    """The kind for a phase or restart code; UNKNOWN for codes not seen yet."""
    known = RESTART_CODES.get(code)
    return known.kind if known is not None else RestartKind.UNKNOWN


def is_stoppage(phase: int) -> bool:
    """True while the game sets up a restart: the reason code or 102."""
    return phase not in (PLAY_PHASE, STOPPING_PHASE)


def restart_side(values: Mapping[str, int]) -> str | None:
    """Team block ("a" or "b") in possession, or None if the pointer matches neither.

    Each team block points at the other one, so the blocks' own addresses
    come from RAM rather than from a second copy of the RAM map.
    """
    ptr = values.get("match.team_in_possession_ptr")
    a_block = values.get("team_b.opposing_team_ptr")
    b_block = values.get("team_a.opposing_team_ptr")
    if ptr is None or ptr == 0:
        return None
    if ptr == a_block:
        return "a"
    if ptr == b_block:
        return "b"
    return None


@dataclass(frozen=True)
class RestartEvent:
    """One restart, reported when it is ready to be taken (phase 102).

    Positions are pitch units; ``out_at`` is the ball where play stopped,
    ``spot`` where the game put it for the restart.
    """

    frame: int
    minute: int | None
    code: int
    kind: RestartKind
    side: str | None  # team block taking it
    human_flag: int | None  # that block's controller number; 0 = computer
    taker_number: int | None  # shirt number
    out_at: tuple[float, float] | None
    spot: tuple[float, float]

    def describe(self) -> str:
        stamp = "  " if self.minute is None else f"{self.minute:>2}'"
        known = RESTART_CODES.get(self.code)
        where = "" if known is None or not known.where() else f", {known.where()}"
        who = "?" if self.side is None else self.side.upper()
        if self.human_flag is not None:
            who += " (computer)" if self.human_flag == 0 else f" (joystick {self.human_flag})"
        taker = "?" if self.taker_number is None else f"#{self.taker_number}"
        out = "" if self.out_at is None else f", play stopped at {_xy(self.out_at)}"
        return (
            f"{stamp} {self.kind.value.upper()} (code {self.code}{where}) for team {who}, "
            f"taker {taker} at {_xy(self.spot)}{out}"
        )


def _xy(p: tuple[float, float]) -> str:
    return f"({p[0]:.0f}, {p[1]:.0f})"


class RestartTracker:
    """Turns a stream of sampled frames into one ``RestartEvent`` per restart.

    Feed it every frame in order. It remembers where the ball was on the first
    frame after play stopped, since by phase 102 the game has moved it to the restart
    spot. A tracker that starts mid-stoppage reports ``out_at`` as None.
    """

    def __init__(self) -> None:
        self._last_phase: int | None = None
        self._out_at: tuple[float, float] | None = None
        self._reported: int | None = None  # code already reported since the last play

    def update(self, frame: int, values: Mapping[str, int]) -> RestartEvent | None:
        phase = values["match.phase"]
        last, self._last_phase = self._last_phase, phase
        ball = (float(values["ball.x"]), float(values["ball.y"]))
        if phase == last:
            return None
        if last == PLAY_PHASE:
            self._out_at = ball
            self._reported = None
        if phase != READY_PHASE:
            return None
        code = values.get("match.restart_code", last if last is not None else 0)
        if code == self._reported:
            # The keeper's ball goes 102 -> 3 -> 102 with no play between
            # (runs/chaser2.csv); that is still one restart.
            return None
        self._reported = code
        side = restart_side(values)
        event = RestartEvent(
            frame=frame,
            minute=game_minute(values),
            code=code,
            kind=restart_kind(code),
            side=side,
            human_flag=None if side is None else values.get(f"team_{side}.human_flag"),
            taker_number=values.get("carrier.number") if values.get(CARRIER_PTR) else None,
            out_at=self._out_at,
            spot=ball,
        )
        self._out_at = None
        return event
