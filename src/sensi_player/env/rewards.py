"""The reward for one decision. All weights are first guesses (docs/design.md).

There is no reward for passing or for finding a star player: paying for
passes teaches passing for its own sake. If goals pay best and passes lead to
goals, they should appear by themselves.

The small rewards are built so that going round in circles earns nothing:
moving the ball back costs what moving it forward paid, losing it costs what
winning it paid, going to it pays what leaving it costs, and a shot on target pays once per attack.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sensi_player.game.match_view import GOAL_HALF_WIDTH, HALF_LENGTH, MatchView
from sensi_player.game.restarts import RestartKind


@dataclass(frozen=True)
class RewardWeights:
    goal: float = 10.0
    conceded: float = -10.0
    ball_forward: float = 0.01  # per pitch unit towards their goal; negative going back
    possession: float = 0.5  # won; the same is taken away when it is lost
    shot_on_target: float = 1.0
    # Per pitch unit our nearest man gets closer to the ball; the same is taken
    # away as the ball leaves him. Off in a match, on in lesson 1 (decision 0010).
    near_ball: float = 0.0
    # Paul wants headed goals to earn more (27 Dec 2026); +2 is the plan. Off
    # until RAM shows who heads the ball: a player's state is not mapped yet.
    headed_goal_bonus: float = 0.0

    def __post_init__(self) -> None:
        if self.headed_goal_bonus:
            raise NotImplementedError("headers are not mapped in RAM yet, so no bonus can be paid")


def _gap(view: MatchView) -> float:
    """Pitch units from the ball to our nearest man."""
    return min(m.at.distance(view.ball) for m in view.us if not m.sent_off)


@dataclass(frozen=True)
class ShotRule:
    """What counts as a shot on target. Guesses until checked against real shots."""

    min_speed: float = 3.0  # pitch units per frame towards the goal; a dribble is slower
    max_distance: float = 200.0  # pitch units from the goal line


@dataclass
class RewardTracker:
    """Scores each decision against the one before. Make a new one per episode."""

    weights: RewardWeights = field(default_factory=RewardWeights)
    shot_rule: ShotRule = field(default_factory=ShotRule)
    _shot_paid: bool = False
    _ours: bool | None = None  # whose ball it was when last known

    def score(self, before: MatchView, now: MatchView) -> dict[str, float]:
        """Reward by event, only for what happened; the step reward is the sum."""
        if before.side != now.side:
            # Half time: the teams swapped blocks, so nothing compares.
            self._ours, self._shot_paid = None, False
            return {}
        w = self.weights
        parts: dict[str, float] = {}
        if scored := now.score_us - before.score_us:
            parts["goal"] = w.goal * scored
        if conceded := now.score_them - before.score_them:
            parts["conceded"] = w.conceded * conceded
        if self._ours is None:
            self._ours = before.we_touched_last
        if now.we_touched_last is not None and now.we_touched_last != self._ours:
            if self._ours is not None:
                parts["possession"] = w.possession if now.we_touched_last else -w.possession
            self._ours = now.we_touched_last
        if self._shot_paid and (not now.in_play or self._ours is False):
            self._shot_paid = False
        # The ball going back to the centre for a kick-off is not a move anyone made.
        if now.restart is not RestartKind.KICK_OFF:
            forward = now.ball.y - before.ball.y
            if forward:
                parts["ball_forward"] = w.ball_forward * forward
            if w.near_ball and (closer := _gap(before) - _gap(now)):
                parts["near_ball"] = w.near_ball * closer
            if not self._shot_paid and self._ours and self._on_target(before, now):
                self._shot_paid = True
                parts["shot_on_target"] = w.shot_on_target
        return parts

    def _on_target(self, before: MatchView, now: MatchView) -> bool:
        """The ball, moving as it does now, would cross the line between the posts."""
        frames = now.frame - before.frame
        if not (before.in_play and now.in_play) or frames <= 0:
            return False
        vx = (now.ball.x - before.ball.x) / frames
        vy = (now.ball.y - before.ball.y) / frames
        to_line = HALF_LENGTH - now.ball.y
        if vy < self.shot_rule.min_speed or not 0 <= to_line <= self.shot_rule.max_distance:
            return False
        return abs(now.ball.x + vx * to_line / vy) <= GOAL_HALF_WIDTH
