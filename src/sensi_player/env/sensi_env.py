"""Sensible Soccer as a Gymnasium environment (milestone 3).

One step holds one stick position for a few frames and returns what the match
looks like then. The emulator stands still between steps, so the result does
not depend on how long the policy takes (decision 0008).

The emulator starts at the first ``reset``, not in the constructor, because
Gymnasium's vector wrappers build a spare environment just to read its spaces.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import gymnasium as gym
import numpy as np

from sensi_player.bridge.client import Sample
from sensi_player.bridge.joystick import NEUTRAL
from sensi_player.bridge.launcher import LaunchConfig
from sensi_player.bridge.stepper import PipeStepper, Stepper, StepperError
from sensi_player.bridge.watch import WatchEntry
from sensi_player.env.actions import ACTION_COUNT, action_to_stick
from sensi_player.env.clearing import Clearing
from sensi_player.env.observation import LIMIT, OBSERVATION_SIZE, FloatArray, observe
from sensi_player.env.rewards import RewardTracker, RewardWeights
from sensi_player.game.match_view import MatchView, ViewBuilder, view_fields
from sensi_player.game.ram_map import RamMap, load_ram_map
from sensi_player.game.restarts import STOPPING_PHASE

log = logging.getLogger(__name__)

MARKER_FIELD = "score.team_a"  # only a goal writes it, so a restore is easy to see
HALF_ENDS = (45, 90)  # game minutes
# Phase 101 lasts a frame or two at any stoppage but hundreds at the end of a half.
HALF_OVER_DECISIONS = 3
# The patched FS-UAE now and then crashes while it loads its Lua script (2 of 8
# started together on Paul's Mac, 27 Dec 2026), so a failed start gets more tries.
START_ATTEMPTS = 4


@dataclass(frozen=True)
class EnvConfig:
    """How an episode runs. Frames are 50 Hz PAL."""

    frames_per_step: int = 4  # 12.5 decisions a second of game time
    max_steps: int = 3000  # 4 minutes of game time, longer than a half; then truncated
    jitter_frames: int = 50  # idle a random 0..N frames after a reset, so starts differ
    end_on_goal: bool = True
    # The lessons' settings (env.lessons). They make it another game than a match.
    clear_opponents: bool = False  # keep the other team, keeper too, off the pitch
    end_when_out: bool = False  # the episode is over once play stops for any reason
    weights: RewardWeights = field(default_factory=RewardWeights)


class SensiEnv(gym.Env[FloatArray, np.int64]):
    """One match in one emulator. Each reset restores one of ``states`` at random."""

    metadata: dict[str, Any] = {"render_modes": []}  # noqa: RUF012 (Gymnasium's own shape)

    def __init__(
        self,
        make_stepper: Callable[[], Stepper],
        states: Sequence[Path],
        ram_map: RamMap,
        config: EnvConfig | None = None,
    ) -> None:
        if not states:
            raise ValueError("need at least one save state to start from")
        self.action_space = gym.spaces.Discrete(ACTION_COUNT)
        self.observation_space = gym.spaces.Box(-LIMIT, LIMIT, (OBSERVATION_SIZE,), np.float32)
        self._make_stepper = make_stepper
        self._states = list(states)
        self._config = config or EnvConfig()
        self._views = ViewBuilder(ram_map)
        self._clearing = Clearing(ram_map, self._views)
        self._stepper: Stepper | None = None
        self._rewards = RewardTracker(self._config.weights)
        self._view: MatchView | None = None
        self._steps = 0
        self._stopping = 0  # decisions in a row that read phase 101
        self._values: Mapping[str, int] = {}  # the last sampled row

    @property
    def view(self) -> MatchView | None:
        """The match as of the last step, for hand-coded bots and logging."""
        return self._view

    def reset(
        self, *, seed: int | None = None, options: dict[str, Any] | None = None
    ) -> tuple[FloatArray, dict[str, Any]]:
        super().reset(seed=seed)
        state = self._states[int(self.np_random.integers(len(self._states)))]
        idle = int(self.np_random.integers(self._config.jitter_frames + 1))
        sample = self._start_match(state, idle)
        self._view = self._look(sample)
        self._rewards = RewardTracker(self._config.weights)
        self._steps = 0
        self._stopping = 0
        return observe(self._view), {"state": state.stem, "idle_frames": idle}

    def step(self, action: np.int64) -> tuple[FloatArray, float, bool, bool, dict[str, Any]]:
        if self._stepper is None or self._view is None:
            raise RuntimeError("call reset() before step()")
        before = self._view
        stick = action_to_stick(int(action), before.side)
        try:
            if self._config.clear_opponents and before.in_play:
                # Every time, because they run back as soon as they are let go.
                self._stepper.write_words(self._clearing.words(self._values))
            sample = self._stepper.step(stick, self._config.frames_per_step)
        except StepperError as exc:
            # One dead emulator must not end days of training: cut the episode
            # short, and the next reset starts another.
            self.close()
            return (
                observe(before),
                0.0,
                False,
                True,
                {
                    "emulator_lost": str(exc),
                    "outcome": "lost",
                    "steps": self._steps,
                },
            )
        now = self._look(sample)
        parts = self._rewards.score(before, now)
        self._view = now
        self._steps += 1
        goal = "goal" in parts or "conceded" in parts
        # The score changes on the very frame play stops, so a goal is never missed.
        out = self._config.end_when_out and before.in_play and not now.in_play
        half_over = self._half_over(before, now)
        terminated = (goal and self._config.end_on_goal) or out or half_over
        truncated = not terminated and self._steps >= self._config.max_steps
        info = {
            "score": (now.score_us, now.score_them),
            "minute": now.minute,
            "rewards": parts,
        }
        if terminated or truncated:
            info["steps"] = self._steps
            info["outcome"] = _outcome(parts, half_over, truncated)
        return observe(now, before), float(sum(parts.values())), terminated, truncated, info

    def close(self) -> None:
        if self._stepper is not None:
            self._stepper.close()
            self._stepper = None
        self._view = None

    def _start_match(self, state: Path, idle: int) -> Sample:
        """Restore ``state`` and wait ``idle`` frames, in a new emulator if need be."""
        for attempt in range(1, START_ATTEMPTS + 1):
            try:
                if self._stepper is None:
                    self._stepper = self._make_stepper()
                    self._stepper.load_state(state)
                    if not self._stepper.is_running():
                        raise StepperError(f"the game is frozen after restoring {state}")
                sample = self._stepper.load_state(state)
                return self._stepper.step(NEUTRAL, idle) if idle else sample
            except StepperError as exc:
                log.warning("match start %d of %d failed: %s", attempt, START_ATTEMPTS, exc)
                self.close()
                if attempt == START_ATTEMPTS:
                    raise
        raise AssertionError("unreachable")

    def _look(self, sample: Sample) -> MatchView:
        self._values = sample.values
        return self._views.build(sample.frame, sample.values)

    def _half_over(self, before: MatchView, now: MatchView) -> bool:
        self._stopping = self._stopping + 1 if now.phase == STOPPING_PHASE else 0
        waited = self._stopping >= HALF_OVER_DECISIONS and now.minute in HALF_ENDS
        return waited or before.side != now.side


def _outcome(parts: Mapping[str, float], half_over: bool, truncated: bool) -> str:
    """Why an episode ended, in one word, for the training log."""
    if "goal" in parts:
        return "goal"
    if "conceded" in parts:
        return "conceded"
    if half_over:
        return "half"
    return "time" if truncated else "out"


def watch_entries(ram_map: RamMap) -> list[WatchEntry]:
    return [WatchEntry(f.name, f.addr, f.type, f.ptr) for f in view_fields(ram_map)]


def make_env(
    launch_config: LaunchConfig,
    states: Sequence[Path],
    ram_map: RamMap | None = None,
    config: EnvConfig | None = None,
) -> SensiEnv:
    """A ``SensiEnv`` with its own FS-UAE process, started at the first reset."""
    ram = ram_map or load_ram_map()
    entries = watch_entries(ram)
    marker = ram.get(MARKER_FIELD).addr

    def start() -> Stepper:
        return PipeStepper(launch_config, entries, marker)

    return SensiEnv(start, states, ram, config)
