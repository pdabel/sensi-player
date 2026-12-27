"""A bot that slides into the other team to collect fouls, and with luck cards.

It exists to find where the game stores yellow and red cards: a lenient
referee books so few tackles that fouling by hand takes too long. It goes for
the man nearest the ball and tries to come at him with the ball on his far
side, because a slide that meets the ball first is a fair tackle.

The referee's rule (docs/ram_notes.md, 27 Dec 2026) decides whom to go for.
Only a hit on the man their side controls counts, near the ball. In the
penalty area there is never a card. Elsewhere it is a straight red if the
fouled man is nearer our goal than every team-mate of the tackler, and
otherwise a yellow by luck. So with ``last_man`` set the bot lets an attacker
run in our half until he is clear of the others, and fouls him anyway just
before he reaches the area.

All ranges and timings are guesses until a run on the real game shows how
often they draw a foul.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from sensi_player.bots.ball_chaser import BallChaser, stick_towards
from sensi_player.bridge.joystick import NEUTRAL, Joystick
from sensi_player.game.restarts import RestartKind
from sensi_player.game.state import GameState, Point

LONG_KICKS = (RestartKind.GOAL_KICK, RestartKind.KEEPER_BALL)


@dataclass(frozen=True)
class FoulerConfig:
    """Distances in pitch units, times in frames (50 Hz PAL)."""

    slide_range: float = 30.0  # slide once the man is this close
    fire_frames: int = 5  # how long fire and the direction are held to start a slide
    recover_frames: int = 45  # from one slide to the next: he has to get up first
    patience_frames: int = 100  # near him this long without a slide: slide from any side
    hold_frames: int = 150  # wait this long with the ball for someone to take it off us
    long_kick_frames: int = 25  # fire held this long on our keeper's kicks
    deadzone: float = 4.0
    carry_radius: float = 16.0  # the ball this close to our keeper is his to kick
    foul_radius: float = 28.0  # no foul is given with the ball further than this from the man
    last_man: bool = False
    # The penalty area is 87 units deep and 143 to each side of the goal centre; these
    # leave a little room. Depths are from our goal line.
    box_depth: float = 95.0
    box_half_width: float = 147.0
    last_chance_depth: float = 135.0  # this near the area, foul even if he is not clear
    danger_depth: float = 300.0  # further out, foul at once


@dataclass
class Fouler:
    """Decides one stick state per call; remembers only its timers between calls."""

    config: FoulerConfig = field(default_factory=FoulerConfig)
    slides: int = 0
    _chaser: BallChaser = field(default_factory=BallChaser)  # restarts and "do I have the ball"
    _slide_start: int | None = None
    _slide_stick: Joystick = NEUTRAL
    _near_since: int | None = None
    _held_since: int | None = None
    _kick_since: int | None = None
    _kick_stick: Joystick = NEUTRAL

    def decide(self, state: GameState) -> Joystick:
        if state.me is None or not state.in_play:
            self._slide_start = self._near_since = self._held_since = None
            if state.me is not None and state.restart_ready and state.restart in LONG_KICKS:
                return self._kick_long(state, state.me)
            self._kick_since = None
            return self._chaser.decide(state)
        if self._kick_since is not None:
            # The ball counts as in play as soon as he touches it; keep fire down for power.
            if self._kick_phase(state) < self.config.long_kick_frames:
                return self._kick_stick
            self._kick_since = None
        since_slide = None if self._slide_start is None else state.frame - self._slide_start
        if since_slide is not None and since_slide < self.config.fire_frames:
            return self._slide_stick
        if self._chaser.has_ball(state):
            return self._give_away(state, state.me)
        self._held_since = None
        if not state.opponents:
            return self._towards(state.me, state.ball)
        ready = since_slide is None or since_slide >= self.config.recover_frames
        return self._hunt(state, state.me, ready)

    def _hunt(self, state: GameState, me: Point, ready: bool) -> Joystick:
        cfg = self.config
        man = state.their_man or min(state.opponents, key=state.ball.distance)
        gap = me.distance(man)
        if not self._worth_a_foul(state, man):
            self._near_since = None
            return self._towards(me, self._far_side(man, state.ball))
        if gap > 2 * cfg.slide_range:
            self._near_since = None
            return self._towards(me, man)
        if self._near_since is None:
            self._near_since = state.frame
        impatient = state.frame - self._near_since >= cfg.patience_frames
        to_man, to_ball = man.minus(me), state.ball.minus(man)
        behind = to_man.x * to_ball.x + to_man.y * to_ball.y > 0
        if not behind and not impatient:
            return self._towards(me, self._far_side(man, state.ball))
        run = self._towards(me, man)
        near_ball = man.distance(state.ball) <= cfg.foul_radius
        if not ready or not near_ball or gap > cfg.slide_range or run == NEUTRAL:
            return run
        self.slides += 1
        self._slide_start = state.frame
        self._near_since = None
        self._slide_stick = replace(run, fire=True)
        return self._slide_stick

    def _worth_a_foul(self, state: GameState, man: Point) -> bool:
        cfg, goal = self.config, state.own_goal
        if not cfg.last_man:
            return True
        depth = abs(man.y - goal.y)
        if depth <= cfg.box_depth and abs(man.x - goal.x) <= cfg.box_half_width:
            return False
        if depth > cfg.danger_depth or depth <= cfg.last_chance_depth:
            return True
        return all(p.distance(goal) > man.distance(goal) for p in state.teammates)

    def _far_side(self, man: Point, ball: Point) -> Point:
        """A spot to slide from: the man between it and the ball."""
        d = man.distance(ball) or 1.0
        reach = 0.8 * self.config.slide_range / d
        away = man.minus(ball)
        return Point(man.x + away.x * reach, man.y + away.y * reach)

    def _kick_long(self, state: GameState, me: Point) -> Joystick:
        """Hoof our keeper's kick upfield, so attacks start far out with room behind our defence.

        Paul's tip for getting attackers clear of all but the last man. The
        press repeats, because the game ignores fire until he is ready.
        """
        if me.distance(state.ball) >= 2 * self.config.carry_radius:
            self._kick_since = None
            return NEUTRAL
        if self._kick_since is None:
            self._kick_since = state.frame
        aim = self._towards(me, state.attack_goal)
        self._kick_stick = replace(aim, fire=True)
        return self._kick_stick if self._kick_phase(state) < self.config.long_kick_frames else aim

    def _kick_phase(self, state: GameState) -> int:
        """Frames into the current press-and-release cycle."""
        assert self._kick_since is not None
        return (state.frame - self._kick_since) % (2 * self.config.long_kick_frames)

    def _give_away(self, state: GameState, me: Point) -> Joystick:
        """Stand still so they come for the ball; kick it upfield if nobody does."""
        if self._held_since is None:
            self._held_since = state.frame
        waited = state.frame - self._held_since - self.config.hold_frames
        if waited < 0:
            return NEUTRAL
        return replace(
            self._towards(me, state.attack_goal), fire=waited % 50 < self.config.fire_frames
        )

    def _towards(self, me: Point, target: Point) -> Joystick:
        return stick_towards(target.minus(me), self.config.deadzone)
