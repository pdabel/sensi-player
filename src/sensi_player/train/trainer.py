"""The training loop: play, learn, save, until told to stop.

It is built to be stopped at any moment. ``should_stop`` is asked before every
decision; the play since the last update is then dropped and everything learned
is saved. A save is also made every minute, so a crash costs little more.
"""

from __future__ import annotations

import csv
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import gymnasium as gym
import numpy as np

from sensi_player.train.learner import Learner, save_latest
from sensi_player.train.ppo import LossParts, Rollout
from sensi_player.train.progress_chart import write_chart
from sensi_player.train.ramp import Ramp
from sensi_player.train.snapshots import (
    DECISIONS_PER_S,
    Snapshot,
    Stopped,
    is_due,
    read_snapshots,
    take_snapshot,
)

RECENT = 200  # episodes in the running success rate
COLUMNS = (
    "decisions",
    "hours",
    "episodes",
    "goals",
    "recent_goal_rate",
    "recent_reward",
    "recent_goal_seconds",
    "decisions_per_s",
    "learning_share",
    "entropy",
    "value_loss",
    "kl",
    "emulators_lost",
    "recent_conceded_rate",  # from here on last, so that older files still fit
    "opponents",
    "forward_passes",  # that reached a team-mate, per recent try
    "goal_rate_at_opponents",  # of the recent tries against the current number
)


@dataclass(frozen=True)
class TrainConfig:
    max_decisions: int | None = None  # over all sittings
    max_seconds: float | None = None  # in this sitting
    save_every_s: float = 60.0
    report_every_s: float = 30.0


@dataclass(frozen=True)
class Episode:
    outcome: str  # goal, conceded, out, time, half, stuck or lost
    reward: float
    decisions: int
    opponents: int
    forward_passes: int


class Player:
    """Plays the current policy in all the copies at once and records what happened."""

    def __init__(self, envs: gym.vector.VectorEnv[Any, Any, Any], seed: int) -> None:
        self.envs = envs
        self.restart(seed)

    def restart(self, seed: int) -> None:
        """Start new tries everywhere; needed at first and after a snapshot's test."""
        self._obs, _ = self.envs.reset(seed=seed)
        self._reward = np.zeros(self.envs.num_envs)

    def rollout(
        self, learner: Learner, should_stop: Callable[[], bool]
    ) -> tuple[Rollout, list[Episode]]:
        cfg, policy, n = learner.config, learner.policy, self.envs.num_envs
        t_max = max(cfg.batch_size // n, 1)
        shape = (t_max, n)
        episodes: list[Episode] = []
        r = Rollout(
            obs=np.zeros((*shape, self._obs.shape[1]), np.float32),
            actions=np.zeros(shape, np.int64),
            log_probs=np.zeros(shape, np.float32),
            values=np.zeros(shape, np.float32),
            rewards=np.zeros(shape, np.float32),
            cut_values=np.zeros(shape, np.float32),
            dones=np.zeros(shape, np.bool_),
            last_values=np.zeros(n, np.float32),
        )
        for t in range(t_max):
            if should_stop():
                raise Stopped
            r.obs[t] = self._obs
            r.values[t] = policy.values(self._obs)
            r.actions[t], r.log_probs[t] = policy.sample(self._obs, learner.rng)
            self._obs, r.rewards[t], ended, cut, infos = self.envs.step(r.actions[t])
            r.dones[t] = ended | cut
            self._reward += r.rewards[t]
            for i in np.flatnonzero(r.dones[t]):
                final = infos["final_info"]
                if cut[i]:
                    r.cut_values[t, i] = policy.values(infos["final_obs"][i][None])[0]
                outcome, steps = str(final["outcome"][i]), int(final["steps"][i])
                episodes.append(
                    Episode(
                        outcome,
                        float(self._reward[i]),
                        steps,
                        int(final["opponents"][i]),
                        int(final["forward_passes"][i]),
                    )
                )
                self._reward[i] = 0.0
        r.last_values[:] = policy.values(self._obs)
        return r, episodes


class Report:
    """One line on screen and in progress.csv every so often, for watching it improve."""

    def __init__(self, path: Path, every_s: float, say: Callable[[str], None]) -> None:
        self._path, self._every_s, self._say = path, every_s, say
        self._recent: deque[Episode] = deque(maxlen=RECENT)
        self._last = time.monotonic()
        self._decisions = 0
        self._learning_s = 0.0
        self._lost = 0

    def add(
        self,
        learner: Learner,
        episodes: list[Episode],
        decisions: int,
        learning_s: float,
        parts: LossParts,
    ) -> None:
        self._lost += sum(e.outcome == "lost" for e in episodes)
        self._recent.extend(e for e in episodes if e.outcome != "lost")
        self._decisions += decisions
        self._learning_s += learning_s
        took = time.monotonic() - self._last
        if took >= self._every_s and self._recent:
            self._write(learner, took, parts)
            self._last = time.monotonic()
            self._decisions, self._learning_s = 0, 0.0

    def leave_out(self, seconds: float) -> None:
        """Time spent testing a snapshot, which is not training speed."""
        self._last += seconds

    def _write(self, learner: Learner, took: float, parts: LossParts) -> None:
        p, recent = learner.progress, self._recent
        goals = [e for e in recent if e.outcome == "goal"]
        goal_s = sum(e.decisions for e in goals) / len(goals) / DECISIONS_PER_S if goals else None
        conceded = sum(e.outcome == "conceded" for e in recent)
        hardest = [e for e in recent if e.opponents == p.opponents]
        scored_now = sum(e.outcome == "goal" for e in hardest)
        row = (
            p.decisions,
            round(p.seconds / 3600, 3),
            p.episodes,
            p.goals,
            round(len(goals) / len(recent), 3),
            round(sum(e.reward for e in recent) / len(recent), 2),
            "" if goal_s is None else round(goal_s, 1),
            round(self._decisions / took),
            round(self._learning_s / took, 3),
            round(parts.entropy, 3),
            round(parts.value_loss, 4),
            round(parts.kl, 4),
            self._lost,
            round(conceded / len(recent), 3),
            p.opponents,
            round(sum(e.forward_passes for e in recent) / len(recent), 2),
            round(scored_now / len(hardest), 3) if hardest else "",
        )
        new = not self._path.exists()
        with self._path.open("a", newline="") as f:
            writer = csv.writer(f)
            if new:
                writer.writerow(COLUMNS)
            writer.writerow(row)
        speed = "" if goal_s is None else f", {goal_s:.0f} s each"
        now = f" ({scored_now} of {len(hardest)} against {p.opponents})" if p.opponents else ""
        against = f", conceded in {conceded}" if conceded else ""
        self._say(
            f"{p.decisions:>10,} decisions, {p.seconds / 3600:5.1f} h: scored in "
            f"{len(goals)} of the last {len(recent)} tries{now}{speed}{against}. "
            f"{self._decisions / took:.0f} decisions/s"
        )


def train(
    learner: Learner,
    make_envs: Callable[[], gym.vector.VectorEnv[Any, Any, Any]],
    folder: Path,
    config: TrainConfig,
    should_stop: Callable[[], bool],
    say: Callable[[str], None] = print,
    max_failures: int = 5,
    test_opponents: tuple[int, ...] | None = None,
) -> None:
    """Train ``learner`` in place until stopped or done; always leaves a fresh save.

    If the copies of the game fail for good, new ones are made, up to
    ``max_failures`` times without an update in between. ``test_opponents``
    makes it a lesson that adds opponents (train.ramp), and is what its tests use.
    """
    started = saved = clock = time.monotonic()
    report = Report(folder / "progress.csv", config.report_every_s, say)

    def done() -> bool:
        most, limit = config.max_decisions, config.max_seconds
        return (
            should_stop()
            or (most is not None and learner.progress.decisions >= most)
            or (limit is not None and time.monotonic() - started >= limit)
        )

    ramp = None if test_opponents is None else Ramp(learner.progress.opponents)

    def set_opponents(envs: gym.vector.VectorEnv[Any, Any, Any], testing: bool = False) -> None:
        if ramp is not None and test_opponents is not None:
            choices = test_opponents if testing else ramp.choices()
            envs.call("set_opponents", choices)  # type: ignore[attr-defined]

    failures = 0
    player: Player | None = None
    try:
        while not done():
            try:
                if player is None:
                    envs = make_envs()
                    set_opponents(envs)
                    player = Player(envs, _fresh_seed(learner))
                if is_due(learner.progress.decisions, read_snapshots(folder)):
                    save_latest(learner, folder)
                    say("Testing a snapshot...")
                    test_start = time.monotonic()
                    set_opponents(player.envs, testing=True)
                    snapshot = take_snapshot(learner, player.envs, folder, done)
                    write_chart(folder)
                    say(describe(snapshot))
                    set_opponents(player.envs)
                    player.restart(_fresh_seed(learner))
                    report.leave_out(time.monotonic() - test_start)
                rollout, episodes = player.rollout(learner, done)
            except Stopped:
                break
            except Exception as exc:
                failures += 1
                if failures >= max_failures:
                    raise
                say(f"The games stopped ({exc}); starting them again.")
                if player is not None:
                    _close(player.envs, force=True)
                player = None
                continue
            failures = 0
            before = learner.progress.decisions
            learn_start = time.monotonic()
            parts = learner.learn(rollout)
            now = time.monotonic()
            p = learner.progress
            p.episodes += len(episodes)
            p.goals += sum(e.outcome == "goal" for e in episodes)
            p.seconds += now - clock
            if ramp is not None and any(
                [
                    ramp.add(e.opponents, e.outcome == "goal")
                    for e in episodes
                    if e.outcome != "lost"
                ]
            ):
                p.opponents = ramp.opponents
                say(f"It scores often enough: now against up to {p.opponents} of their men.")
                set_opponents(player.envs)
            clock = now
            report.add(learner, episodes, p.decisions - before, now - learn_start, parts)
            if now - saved >= config.save_every_s:
                save_latest(learner, folder)
                saved = now
    finally:
        save_latest(learner, folder)
        if player is not None:
            _close(player.envs)


def _fresh_seed(learner: Learner) -> int:
    """Another one each time, or every restart would replay the same waits."""
    return int(learner.rng.integers(2**31))


def describe(s: Snapshot) -> str:
    text = f"Snapshot {s.number} at {s.decisions:,} decisions: scored in {s.goals} of {s.tries}"
    if s.goal_seconds is not None:
        text += f", {s.goal_seconds:.0f} s each"
    if s.conceded:
        text += f", conceded in {s.conceded}"
    return text + (".  *** LEAP ***" if s.leap else ".")


def _close(envs: gym.vector.VectorEnv[Any, Any, Any], force: bool = False) -> None:
    """Close without hanging or failing: the copies may be dead already.

    ``force`` kills their processes; an emulator quits by itself when its
    process is gone, because their pipe closes.
    """
    try:
        if isinstance(envs, gym.vector.AsyncVectorEnv):
            envs.close(timeout=20, terminate=force)
        else:
            envs.close()
    except Exception as exc:
        print(f"Closing the games: {exc}")
