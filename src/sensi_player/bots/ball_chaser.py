"""Milestone 2 bot: run at the ball, then dribble at goal and shoot.

It is deliberately dumb. Its job is to prove that the RAM map and the
joystick path agree with the screen before any learning starts: if it runs
the wrong way, a sign or an address is wrong.

Directions are pitch units; ``down_is_plus_y`` says whether pushing the stick
down increases y, which the first run on the real game settles.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sensi_player.bridge.joystick import NEUTRAL, Joystick
from sensi_player.game.state import GameState, Point


@dataclass(frozen=True)
class ChaserConfig:
    deadzone: float = 4.0  # pitch units; inside it an axis is left alone
    shoot_range: float = 110.0  # shoot once this close to the goal centre (guess)
    shoot_frames: int = 15  # fire held this many frames = kick power ($C0EF68, BALL_PHYSICS.md)
    down_is_plus_y: bool = True
    control_radius: float = 16.0  # ball this close to our carrier counts as at his feet (guess)


def stick_towards(delta: Point, deadzone: float, down_is_plus_y: bool = True) -> Joystick:
    """8-way stick pointing along ``delta``; an axis much smaller than the other is dropped.

    Dropping the minor axis below 40% of the major one keeps the stick on the
    nearest of the 8 directions instead of zig-zagging.
    """
    ax, ay = abs(delta.x), abs(delta.y)
    use_x = ax > deadzone and ax >= 0.4 * ay
    use_y = ay > deadzone and ay >= 0.4 * ax
    down = use_y and ((delta.y > 0) == down_is_plus_y)
    up = use_y and not down
    return Joystick(
        up=up,
        down=down,
        left=use_x and delta.x < 0,
        right=use_x and delta.x > 0,
    )


@dataclass
class BallChaser:
    """Decides one stick state per call; keeps only the shot timer between calls."""

    config: ChaserConfig = field(default_factory=ChaserConfig)
    _shot_frames_left: int = 0

    def has_ball(self, state: GameState) -> bool:
        """The carrier pointer keeps the last toucher, so also ask the ball to be close."""
        return (
            state.i_have_ball
            and state.me is not None
            and state.me.distance(state.ball) < self.config.control_radius
        )

    def decide(self, state: GameState) -> Joystick:
        cfg = self.config
        if state.me is None:
            self._shot_frames_left = 0
            return NEUTRAL
        if not state.in_play:
            # Kick-offs, corners, throw-ins, keeper's ball: if the ball waits at our
            # feet it is ours to take, so tap fire towards goal about once a second.
            # The carrier pointer is no help here: it names the last toucher, who
            # for a corner is a defender.
            ours = state.me.distance(state.ball) < 2 * cfg.control_radius
            return self._aim(state, fire=ours and state.frame % 50 < 5)
        if self._shot_frames_left > 0:
            self._shot_frames_left -= 1
            return self._aim(state, fire=True)
        if self.has_ball(state):
            if state.me.distance(state.attack_goal) < cfg.shoot_range:
                self._shot_frames_left = cfg.shoot_frames - 1
                return self._aim(state, fire=True)
            return self._aim(state, fire=False)
        return stick_towards(state.ball.minus(state.me), cfg.deadzone, cfg.down_is_plus_y)

    def _aim(self, state: GameState, fire: bool) -> Joystick:
        assert state.me is not None
        d = state.attack_goal.minus(state.me)
        s = stick_towards(d, self.config.deadzone, self.config.down_is_plus_y)
        return Joystick(up=s.up, down=s.down, left=s.left, right=s.right, fire=fire)
