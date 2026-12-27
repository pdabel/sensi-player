"""The curriculum: what each lesson changes about an episode (docs/design.md).

A lesson only changes how tries start, end and pay, so the policy sees and does
the same things in every lesson and can carry on from one to the next.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from sensi_player.env.rewards import RewardWeights
from sensi_player.env.sensi_env import EnvConfig


@dataclass(frozen=True)
class Lesson:
    env: EnvConfig
    run: str  # the usual name for a training run on it
    varied_starts: bool = False  # from a pool of moments (train.state_pool), not kick-off
    # For lessons that add opponents as the bot improves (train.ramp): what the
    # snapshots' test draws from. It stays the same, so snapshots compare.
    test_opponents: tuple[int, ...] | None = None


# Lesson 1: score in an empty goal. 40 s of game time is long enough to
# run the ball in from kick-off, even clumsily (a guess), and too short to dawdle.
# Without the pay for going to the ball it never found out what to do after a kick:
# on the toy pitch it kicked once and stood still, 140,000 decisions long.
EMPTY_GOAL = EnvConfig(
    max_steps=500,
    opponents=(0,),
    end_when_out=True,
    mend_slides=True,
    weights=RewardWeights(near_ball=0.005),
)

# Lesson 2: score before the computer does, from any moment of a match. A minute
# of play holds several attacks each way; the next goal ends the try. It still has
# to learn to fetch the ball from anywhere, so lesson 1's pay for that stays.
COMPUTER = EnvConfig(
    max_steps=750,
    jitter_frames=10,
    skip_stoppages=True,
    mend_slides=True,
    weights=RewardWeights(near_ball=0.005),
)

# The exam for lesson 2, not a lesson: whole matches from kick-off. About 6
# minutes of play make 4500 decisions, so the limit only catches a stuck match.
WHOLE_MATCH = EnvConfig(max_steps=9000, end_on_goal=False, skip_stoppages=True, whole_match=True)

LESSONS: Mapping[str, Lesson] = {
    "empty-goal": Lesson(EMPTY_GOAL, "lesson1"),
    "computer": Lesson(COMPUTER, "lesson2", varied_starts=True, test_opponents=(1, 4, 7, 11)),
}
