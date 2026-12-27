"""The curriculum: what each lesson changes about an episode (docs/design.md).

A lesson is only an ``EnvConfig``, so the policy sees and does the same things
in every lesson and can carry on from one to the next.
"""

from __future__ import annotations

from collections.abc import Mapping

from sensi_player.env.rewards import RewardWeights
from sensi_player.env.sensi_env import EnvConfig

# Lesson 1: score in an empty goal. 40 s of game time is long enough to
# run the ball in from kick-off, even clumsily (a guess), and too short to dawdle.
# Without the pay for going to the ball it never found out what to do after a kick:
# on the toy pitch it kicked once and stood still, 140,000 decisions long.
EMPTY_GOAL = EnvConfig(
    max_steps=500,
    clear_opponents=True,
    end_when_out=True,
    weights=RewardWeights(near_ball=0.005),
)

LESSONS: Mapping[str, EnvConfig] = {"empty-goal": EMPTY_GOAL, "match": EnvConfig()}
