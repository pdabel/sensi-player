"""The kick-off lob sweep: which kick, fire tap and aftertouch score straight from kick-off.

Paul used to score from kick-off with a long, bending lob that beat the
keeper into a corner, and has lost the knack. The game is deterministic from
a save state, so one fixed kick-off can be replayed with every combination of
stick moves and the scoring ones kept. This module holds the parts with no
emulator in them: the grid of recipes, turning a recipe into stick steps,
judging one replay from its sampled frames, and ranking the winners by how
forgiving they are, since a human cannot hit one exact frame.

Directions in a recipe are relative to the attack: forward is towards the
goal we attack, left is the kicker's left as he runs forward. All times are
frames at 50 Hz PAL (20 ms each). Pitch y grows down the screen.
"""

from __future__ import annotations

import dataclasses
import itertools
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field

from sensi_player.bridge.joystick import NEUTRAL, Joystick

FRAME_MS = 20
NONE = "-"
# Relative directions; "-" means let go of the stick.
DIRECTIONS = ("F", "FL", "FR", "L", "R", "B", "BL", "BR")
PLAY_PHASE = 100
# Frames after the fire press with no kick before a replay counts as "no_kick".
KICK_GRACE = 40
# Frames after the kick before giving up on the ball going dead; a long lob
# from the centre spot lands in about 3 s.
MAX_FLIGHT = 500
PASS_HOLD = 1  # a tap: the shortest press, for the kick-off pass


@dataclass(frozen=True)
class Recipe:
    """One kick-off attempt, timed from the first frame the kicker accepts fire.

    ``aim`` is held ``pre_aim`` frames, then with fire for ``hold`` frames. The
    stick is let go for ``delay`` frames, then ``after`` (the aftertouch) is
    held ``length`` frames. ``wait`` frames of doing nothing come first, to
    test how much a late human start matters.

    With ``pass_dir`` set, the kick-off is a short pass that way instead, and
    the shot follows ``gap`` frames later, taken by whoever receives it.
    """

    aim: str
    hold: int
    after: str
    delay: int
    length: int
    pre_aim: int = 3
    wait: int = 0
    pass_dir: str = NONE
    gap: int = 0

    def __post_init__(self) -> None:
        if self.aim not in DIRECTIONS or self.after not in (*DIRECTIONS, NONE):
            raise ValueError(f"bad direction in {self}")
        if self.hold < 1 or self.pre_aim < 0 or self.delay < 0 or self.wait < 0:
            raise ValueError(f"bad timing in {self}")
        if self.pass_dir not in (*DIRECTIONS, NONE) or self.gap < 0:
            raise ValueError(f"bad pass in {self}")
        if self.after != NONE and self.length < 1:
            raise ValueError(f"aftertouch needs a length: {self}")

    def key(self) -> str:
        """Stable text id, used to resume a sweep and to name files."""
        return (
            f"{self.aim}_h{self.hold}_{self.after}_d{self.delay}_l{self.length}"
            f"_p{self.pre_aim}_w{self.wait}"
            + (f"_pass{self.pass_dir}{self.gap}" if self.pass_dir != NONE else "")
        )

    def press_frame(self) -> int:
        """Frame of the fire press, counted from the first frame fire is accepted."""
        return self.wait + self.pre_aim


def stick_for(direction: str, attack_up: bool, fire: bool = False) -> Joystick:
    """Screen stick for a relative direction.

    Attacking up the screen, the kicker's left is screen left; attacking
    down, it is screen right.
    """
    if direction == NONE:
        return Joystick(fire=fire)
    forward = "F" in direction
    back = "B" in direction
    left = "L" in direction
    right = "R" in direction
    if not attack_up:
        forward, back, left, right = back, forward, right, left
    return Joystick(up=forward, down=back, left=left, right=right, fire=fire)


def steps(recipe: Recipe, lead_in: int, attack_up: bool) -> list[tuple[Joystick, int]]:
    """Stick steps from the restore: ``lead_in`` idle frames reach the first accepted frame."""
    out: list[tuple[Joystick, int]] = []
    idle = lead_in + recipe.wait
    if idle > 0:
        out.append((NEUTRAL, idle))
    if recipe.pass_dir != NONE:
        if recipe.pre_aim > 0:
            out.append((stick_for(recipe.pass_dir, attack_up), recipe.pre_aim))
        out.append((stick_for(recipe.pass_dir, attack_up, fire=True), PASS_HOLD))
        if recipe.gap > 0:
            out.append((NEUTRAL, recipe.gap))
    if recipe.pre_aim > 0:
        out.append((stick_for(recipe.aim, attack_up), recipe.pre_aim))
    out.append((stick_for(recipe.aim, attack_up, fire=True), recipe.hold))
    if recipe.after != NONE:
        if recipe.delay > 0:
            out.append((NEUTRAL, recipe.delay))
        out.append((stick_for(recipe.after, attack_up), recipe.length))
    out.append((NEUTRAL, 1))
    return out


def grid(
    aims: Sequence[str],
    holds: Sequence[int],
    afters: Sequence[str],
    delays: Sequence[int],
    lengths: Sequence[int],
    pre_aim: int = 3,
    passes: Sequence[str] = (NONE,),
    gaps: Sequence[int] = (0,),
) -> list[Recipe]:
    """Every combination; "no aftertouch" appears once per aim and hold, not per timing.

    ``passes`` may hold "-" for shooting straight from the kick-off; each
    real pass direction is tried with every ``gaps`` value.
    """
    kick_offs = [(p, g) for p in passes for g in ((0,) if p == NONE else gaps)]
    out: list[Recipe] = []
    for (pass_dir, gap), aim, hold in itertools.product(kick_offs, aims, holds):
        for after in afters:
            if after == NONE:
                out.append(Recipe(aim, hold, NONE, 0, 0, pre_aim, 0, pass_dir, gap))
                continue
            for delay, length in itertools.product(delays, lengths):
                out.append(Recipe(aim, hold, after, delay, length, pre_aim, 0, pass_dir, gap))
    return out


def screen_text(stick: Joystick) -> str:
    """Stick as Paul would say it: "up-left + fire", or "let go"."""
    vertical = "up" if stick.up else "down" if stick.down else ""
    horizontal = "left" if stick.left else "right" if stick.right else ""
    direction = "-".join(p for p in (vertical, horizontal) if p)
    if stick.fire:
        return f"{direction} + fire" if direction else "fire"
    return direction or "let go"


def describe(recipe: Recipe, attack_up: bool) -> list[str]:
    """Frame-by-frame lines a person can follow, starting when fire is first accepted."""
    lines: list[str] = []
    t = 0
    timeline = steps(recipe, 0, attack_up)[:-1]
    for stick, frames in timeline:
        ms = frames * FRAME_MS
        lines.append(f"frames {t}-{t + frames - 1} ({ms} ms): {screen_text(stick)}")
        t += frames
    lines.append(f"frame {t} on: let go")
    return lines


@dataclass(frozen=True)
class Geometry:
    """Where things sit in RAM terms that judging a replay needs."""

    player_base: int
    record_size: int
    goal_centre_x: int = 304  # docs/ram_notes.md: goal records sit at x 268


def player_index(ptr: int, geo: Geometry) -> int:
    """Player record number 0..21 for a carrier pointer, -1 for none or anything else."""
    addr = ptr % 0x1000000
    if addr == 0:
        return -1
    off = addr - geo.player_base
    if off < 0 or off % geo.record_size:
        return -1
    k = off // geo.record_size
    return k if k < 22 else -1


def our_side(values: Mapping[str, int]) -> str:
    """Team block driven by port 1: its human flag reads 1 (docs/ram_notes.md)."""
    a, b = values["team_a.human_flag"], values["team_b.human_flag"]
    if a == 1 and b != 1:
        return "a"
    if b == 1 and a != 1:
        return "b"
    raise ValueError(f"cannot tell which team port 1 plays: flags a={a} b={b}")


def attacks_up(values: Mapping[str, int], side: str) -> bool:
    """True if our team attacks the top goal: our keeper stands below the ball."""
    keeper = values["player00.y" if side == "a" else "player11.y"]
    return keeper > values["ball.y"]


LINEUP_PHASE = 102
KICK_OFF_CODE = 0  # match.sub_state during a kick-off line-up (PR 8 restart codes)


def our_kick_off(values: Mapping[str, int], block: int) -> bool:
    """True while our team lines up to take a kick-off.

    During a line-up match.team_in_possession_ptr points at the team block
    that takes the restart (docs/ram_notes.md, PR 8); ``block`` is ours.
    """
    return (
        values["match.phase"] == LINEUP_PHASE
        and values["match.sub_state"] == KICK_OFF_CODE
        and values["match.team_in_possession_ptr"] % 0x1000000 == block
    )


@dataclass
class Outcome:
    """What one replay did. ``result`` is goal, no_kick, timeout or stopped."""

    result: str = "running"
    kicked_at: int = -1  # frame (from the restore) play started
    ended_at: int = -1
    restart_code: int = -1  # match.sub_state when play stopped
    max_lift: int = 0  # largest ball_shadow.y - ball.y, pitch units: how high it went
    last_x: int = 0  # ball x in the last frame of play
    last_y: int = 0
    touches: list[int] = field(default_factory=list)  # carriers after the kick, in order
    opponent_touched: bool = False  # an opponent (the keeper, say) had it after the kick
    max_power: int = 0  # input.fire_power_counter, to learn what the fire hold does

    @property
    def goal(self) -> bool:
        return self.result == "goal"

    @property
    def clean(self) -> bool:
        """Scored with no opponent touching it: the keeper was beaten, not fumbling."""
        return self.goal and not self.opponent_touched

    def corner_offset(self, geo: Geometry) -> int:
        """Ball x minus the goal centre when play stopped; big means near a post."""
        return self.last_x - geo.goal_centre_x


class Judge:
    """Follows one replay frame by frame and decides when it is over.

    ``press`` is the frame (from the restore) of the fire press. The kicker is
    the first player seen carrying the ball; any other player who carries
    it afterwards is a touch. A clean goal has no opponent touches; a team
    mate receiving a kick-off pass is fine.
    """

    def __init__(self, press: int, geo: Geometry, side: str) -> None:
        self.press = press
        self.geo = geo
        self.side = side
        self.outcome = Outcome()
        self._score0: int | None = None
        self._kicker = -1

    @property
    def done(self) -> bool:
        return self.outcome.result != "running"

    def feed(self, rel_frame: int, values: Mapping[str, int]) -> bool:
        """Take one sampled frame; returns True once the replay is decided."""
        if self.done:
            return True
        o = self.outcome
        score = values[f"score.team_{self.side}"]
        if self._score0 is None:
            self._score0 = score
        phase = values["match.phase"]
        o.max_power = max(o.max_power, values.get("input.fire_power_counter", 0))
        carrier = player_index(values["match.ball_carrier_ptr"], self.geo)
        if self._kicker < 0:
            # The first carrier seen, at the line-up or on the kick, is the kicker.
            self._kicker = carrier
        if o.kicked_at < 0:
            if phase == PLAY_PHASE:
                o.kicked_at = rel_frame
            elif rel_frame > self.press + KICK_GRACE:
                o.result = "no_kick"
                o.ended_at = rel_frame
            return self.done
        if carrier >= 0 and carrier != self._kicker and carrier not in o.touches:
            o.touches.append(carrier)
            if (carrier < 11) != (self.side == "a"):
                o.opponent_touched = True
        if phase == PLAY_PHASE:
            o.max_lift = max(o.max_lift, values["ball_shadow.y"] - values["ball.y"])
            o.last_x, o.last_y = values["ball.x"], values["ball.y"]
            if rel_frame - o.kicked_at > MAX_FLIGHT:
                o.result = "timeout"
                o.ended_at = rel_frame
            return self.done
        o.ended_at = rel_frame
        o.restart_code = values["match.sub_state"]
        o.result = "goal" if score > self._score0 else "stopped"
        return True


def neighbours(recipe: Recipe, axes: Mapping[str, Sequence[int]]) -> Iterator[Recipe]:
    """Recipes one grid step away on a timing axis (hold, delay, length).

    A human misses by a frame or two; a recipe whose neighbours also score
    is one a person can actually repeat.
    """
    for name, values in axes.items():
        current = getattr(recipe, name)
        if current not in values:
            continue
        i = list(values).index(current)
        for j in (i - 1, i + 1):
            if 0 <= j < len(values):
                yield _with(recipe, name, values[j])


def _with(recipe: Recipe, name: str, value: int) -> Recipe:
    if name == "hold":
        return dataclasses.replace(recipe, hold=value)
    if name == "delay":
        return dataclasses.replace(recipe, delay=value)
    if name == "length":
        return dataclasses.replace(recipe, length=value)
    if name == "gap":
        return dataclasses.replace(recipe, gap=value)
    raise ValueError(f"not a timing axis: {name}")


@dataclass(frozen=True)
class Ranked:
    recipe: Recipe
    clean: bool  # scored with no opponent touching the ball
    neighbours_scoring: int
    neighbours_tried: int

    @property
    def forgiveness(self) -> float:
        return self.neighbours_scoring / self.neighbours_tried if self.neighbours_tried else 0.0


def rank(
    results: Mapping[str, tuple[Recipe, Outcome]],
    axes: Mapping[str, Sequence[int]],
) -> list[Ranked]:
    """Scoring recipes, clean ones first, then the most forgiving, then the simplest."""
    out: list[Ranked] = []
    for recipe, outcome in results.values():
        if not outcome.goal:
            continue
        tried = scored = 0
        for n in neighbours(recipe, axes):
            if n.key() in results:
                tried += 1
                scored += results[n.key()][1].goal
        out.append(Ranked(recipe, outcome.clean, scored, tried))
    out.sort(key=lambda r: (not r.clean, -r.forgiveness, -r.neighbours_scoring, r.recipe.key()))
    return out


def parse_list(text: str) -> list[int]:
    return [int(part) for part in text.split(",") if part.strip()]


def parse_dirs(text: str, allow_none: bool) -> list[str]:
    dirs = [part.strip().upper() for part in text.split(",") if part.strip()]
    allowed: Iterable[str] = (*DIRECTIONS, NONE) if allow_none else DIRECTIONS
    bad = [d for d in dirs if d not in allowed]
    if bad:
        raise ValueError(f"unknown directions {bad}; use {', '.join(allowed)}")
    return dirs


CSV_FIELDS = (
    "key",
    "aim",
    "hold",
    "after",
    "delay",
    "length",
    "pre_aim",
    "wait",
    "pass_dir",
    "gap",
    "result",
    "clean",
    "kicked_at",
    "ended_at",
    "restart_code",
    "max_lift",
    "last_x",
    "last_y",
    "touches",
    "opponent_touched",
    "max_power",
    "dropped",
)


def to_row(recipe: Recipe, outcome: Outcome, dropped: int = 0) -> dict[str, str]:
    """One results.csv row; ``dropped`` counts sampled frames the bridge lost."""
    values: dict[str, object] = {
        "key": recipe.key(),
        "aim": recipe.aim,
        "hold": recipe.hold,
        "after": recipe.after,
        "delay": recipe.delay,
        "length": recipe.length,
        "pre_aim": recipe.pre_aim,
        "wait": recipe.wait,
        "pass_dir": recipe.pass_dir,
        "gap": recipe.gap,
        "result": outcome.result,
        "clean": int(outcome.clean),
        "kicked_at": outcome.kicked_at,
        "ended_at": outcome.ended_at,
        "restart_code": outcome.restart_code,
        "max_lift": outcome.max_lift,
        "last_x": outcome.last_x,
        "last_y": outcome.last_y,
        "touches": " ".join(str(t) for t in outcome.touches),
        "opponent_touched": int(outcome.opponent_touched),
        "max_power": outcome.max_power,
        "dropped": dropped,
    }
    return {k: str(values[k]) for k in CSV_FIELDS}


def from_row(row: Mapping[str, str]) -> tuple[Recipe, Outcome]:
    """Read back a results.csv row, so a stopped sweep can resume."""
    recipe = Recipe(
        aim=row["aim"],
        hold=int(row["hold"]),
        after=row["after"],
        delay=int(row["delay"]),
        length=int(row["length"]),
        pre_aim=int(row["pre_aim"]),
        wait=int(row["wait"]),
        pass_dir=row.get("pass_dir") or NONE,
        gap=int(row.get("gap") or 0),
    )
    outcome = Outcome(
        result=row["result"],
        kicked_at=int(row["kicked_at"]),
        ended_at=int(row["ended_at"]),
        restart_code=int(row["restart_code"]),
        max_lift=int(row["max_lift"]),
        last_x=int(row["last_x"]),
        last_y=int(row["last_y"]),
        touches=[int(t) for t in row["touches"].split()],
        opponent_touched=row.get("opponent_touched") == "1",
        max_power=int(row["max_power"]),
    )
    return recipe, outcome
