"""Numbered snapshots of the bot, each given the same test, to see when it leaps ahead.

The scoring rate during training is a poor guide: the bot changes while it is
being counted. So every so often the bot is frozen, saved under a number, and
made to play a fixed number of tries from the same starts as every snapshot
before it, learning nothing meanwhile.

A few lucky tries look like a leap too. One is marked only if the snapshot beats
the last marked one by more than luck explains, and then does it again in
a second test on new starts (Fisher's exact test, 1 in 200, both times).
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

import gymnasium as gym
import numpy as np

from sensi_player.train.learner import Learner
from sensi_player.train.network import Policy

FOLDER = "snapshots"
TABLE = "snapshots.csv"
TEST_TRIES = 40
TEST_SEED = 1_000_000  # far from the training seeds; the same for every snapshot
SECOND_TEST_SEED = 2_000_000
LUCK = 0.005  # how likely chance alone may be to give such a difference
FIRST_GAP = 50_000  # decisions; early on it changes fast
GROWTH = 0.1  # later a snapshot comes each time it has trained 10% longer
DECISIONS_PER_S = 12.5  # of game time: 4 frames each at 50 Hz PAL


class Stopped(Exception):
    """Asked to stop in the middle of play."""


@dataclass(frozen=True)
class TestResult:
    __test__ = False  # not a pytest class

    goals: int
    tries: int
    goal_decisions: int  # over all the tries that scored
    conceded: int = 0


@dataclass(frozen=True)
class Snapshot:
    """One line of snapshots.csv. ``goals`` of ``tries`` is the test all of them get."""

    number: int
    decisions: int
    hours: float
    goals: int
    tries: int
    goal_seconds: float | None  # average time to score; None if it never did
    second_goals: int = 0  # the second test, only given when the first looks like a leap
    second_tries: int = 0
    leap: bool = False
    conceded: int = 0  # tries the other team ended with a goal

    @property
    def rate(self) -> float:
        return self.goals / self.tries

    @property
    def both(self) -> tuple[int, int]:
        return self.goals + self.second_goals, self.tries + self.second_tries


def snapshot_path(folder: Path, number: int) -> Path:
    return folder / FOLDER / f"{number:04d}.npz"


def read_snapshots(folder: Path) -> list[Snapshot]:
    path = folder / TABLE
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return [
            Snapshot(
                number=int(r["number"]),
                decisions=int(r["decisions"]),
                hours=float(r["hours"]),
                goals=int(r["goals"]),
                tries=int(r["tries"]),
                goal_seconds=float(r["goal_seconds"]) if r["goal_seconds"] else None,
                second_goals=int(r["second_goals"]),
                second_tries=int(r["second_tries"]),
                leap=r["leap"] == "yes",
                conceded=int(r.get("conceded") or 0),  # not in the first runs
            )
            for r in csv.DictReader(f)
        ]


def _write_snapshots(folder: Path, snapshots: Sequence[Snapshot]) -> None:
    half_written = folder / f"{TABLE}.tmp"
    with half_written.open("w", newline="") as f:
        writer = csv.DictWriter(f, [x.name for x in fields(Snapshot)])
        writer.writeheader()
        for s in snapshots:
            writer.writerow({**asdict(s), "leap": "yes" if s.leap else ""})
    half_written.replace(folder / TABLE)


def is_due(decisions: int, snapshots: Sequence[Snapshot]) -> bool:
    if not snapshots:
        return True  # number 0 is the beginner
    last = snapshots[-1].decisions
    return decisions >= last + max(FIRST_GAP, GROWTH * last)


def chance_of_luck(goals: int, tries: int, base_goals: int, base_tries: int) -> float:
    """How likely at least ``goals`` would be if the two were equally good (Fisher)."""
    scored, everything = goals + base_goals, tries + base_tries
    ways = sum(
        math.comb(tries, k) * math.comb(base_tries, scored - k)
        for k in range(goals, min(tries, scored) + 1)
    )
    return ways / math.comb(everything, scored)


@dataclass(frozen=True)
class Try:
    outcome: str
    decisions: int
    score: tuple[int, int]  # us, them, when it ended


def play_tries(
    envs: gym.vector.VectorEnv[Any, Any, Any],
    policy: Policy,
    tries: int,
    seed: int,
    should_stop: Callable[[], bool],
    report: Callable[[Try], None] = lambda _: None,
) -> list[Try]:
    """Let ``policy`` play ``tries`` tries, shared out evenly over the copies in advance.

    Counting the first ones to finish instead would favour quick tries.
    """
    n = envs.num_envs
    left = np.array([tries // n + (i < tries % n) for i in range(n)])
    rng = np.random.default_rng(seed)
    obs, _ = envs.reset(seed=seed)
    played: list[Try] = []
    while left.any():
        if should_stop():
            raise Stopped
        obs, _, ended, cut, infos = envs.step(policy.sample(obs, rng)[0])
        for i in np.flatnonzero((ended | cut) & (left > 0)):
            final = infos["final_info"]
            outcome = str(final["outcome"][i])
            if outcome == "lost":
                continue  # the emulator's fault: play that one again
            left[i] -= 1
            score = int(final["score_us"][i]), int(final["score_them"][i])
            played.append(Try(outcome, int(final["steps"][i]), score))
            report(played[-1])
    return played


def run_test(
    envs: gym.vector.VectorEnv[Any, Any, Any],
    policy: Policy,
    tries: int,
    seed: int,
    should_stop: Callable[[], bool],
) -> TestResult:
    played = play_tries(envs, policy, tries, seed, should_stop)
    goals = [t for t in played if t.outcome == "goal"]
    conceded = sum(t.outcome == "conceded" for t in played)
    return TestResult(len(goals), tries, sum(t.decisions for t in goals), conceded)


def take_snapshot(
    learner: Learner,
    envs: gym.vector.VectorEnv[Any, Any, Any],
    folder: Path,
    should_stop: Callable[[], bool],
) -> Snapshot:
    """Save the bot under the next number, test it and add it to the table.

    Stopped half-way it leaves no line in the table, so the test is simply
    done again, on the same bot, when training resumes.
    """
    earlier = read_snapshots(folder)
    number = len(earlier)
    learner.save(snapshot_path(folder, number))
    first = run_test(envs, learner.policy, TEST_TRIES, TEST_SEED, should_stop)
    second = TestResult(0, 0, 0)
    leap = False
    base = _level_to_beat(earlier)
    looks_better = base is None or chance_of_luck(first.goals, first.tries, *base.both) < LUCK
    if looks_better:
        second = run_test(envs, learner.policy, TEST_TRIES, SECOND_TEST_SEED, should_stop)
        leap = base is not None and (chance_of_luck(second.goals, second.tries, *base.both) < LUCK)
    snapshot = Snapshot(
        number=number,
        decisions=learner.progress.decisions,
        hours=round(learner.progress.seconds / 3600, 3),
        goals=first.goals,
        tries=first.tries,
        goal_seconds=(
            round(first.goal_decisions / first.goals / DECISIONS_PER_S, 1) if first.goals else None
        ),
        second_goals=second.goals,
        second_tries=second.tries,
        leap=leap,
        conceded=first.conceded,
    )
    _write_snapshots(folder, [*earlier, snapshot])
    return snapshot


def _level_to_beat(earlier: Sequence[Snapshot]) -> Snapshot | None:
    """The last leap, or the beginner; both had two tests, so are known better."""
    leaps = [s for s in earlier if s.leap]
    return leaps[-1] if leaps else (earlier[0] if earlier else None)
