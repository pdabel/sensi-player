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
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import gymnasium as gym
import numpy as np

from sensi_player.bridge.client import Sample
from sensi_player.bridge.joystick import NEUTRAL, Joystick
from sensi_player.bridge.launcher import LaunchConfig
from sensi_player.bridge.stepper import PipeStepper, Stepper, StepperError
from sensi_player.bridge.watch import WatchEntry
from sensi_player.env.actions import ACTION_COUNT, action_to_stick
from sensi_player.env.clearing import Clearing
from sensi_player.env.observation import LIMIT, OBSERVATION_SIZE, FloatArray, observe
from sensi_player.env.passes import PassCounter
from sensi_player.env.rewards import RewardTracker, RewardWeights
from sensi_player.env.slides import SlideMender, slide_fields
from sensi_player.game.match_view import (
    HALF_LENGTH,
    HALF_WIDTH,
    MatchView,
    ViewBuilder,
    view_fields,
)
from sensi_player.game.ram_map import RamMap, load_ram_map
from sensi_player.game.restarts import PLAY_PHASE, READY_PHASE, STOPPING_PHASE
from sensi_player.game.state import PLAYERS_PER_TEAM

log = logging.getLogger(__name__)

MARKER_FIELD = "score.team_a"  # only a goal writes it, so a restore is easy to see
HALF_ENDS = (45, 90)  # game minutes
# Phase 101 lasts a frame or two at any stoppage but hundreds at the end of a half.
HALF_OVER_DECISIONS = 3
# The patched FS-UAE now and then crashes while it loads its Lua script (2 of 8
# started together on Paul's Mac, 27 Dec 2026), so a failed start gets more tries.
START_ATTEMPTS = 4
FIRE = Joystick(fire=True)
SKIP_FRAMES = 10  # at a time, while men walk to a restart
# Now and then a move just before a restart makes the game wait for fire (the bench,
# perhaps): the restart was ready and is suddenly being set up again.
PATIENCE = 600  # frames of a stoppage before trying fire; nearly all are over by then
PATIENCE_READY = 50  # if the restart had been ready already
LONGEST_SKIP = 1500  # frames, 30 s; the longest stoppage on record took about 600
# The game plays on through the 90th minute, so the clock alone does not end a
# match. These are fouling_bot.py's signs of the final whistle, in frames.
LOST = 60.0  # pitch units outside the lines
WHISTLE_STOPPING = 50  # phase 101 this long
WHISTLE_STOPPED = 400  # any stoppage this long after 90'


@dataclass(frozen=True)
class EnvConfig:
    """How an episode runs. Frames are 50 Hz PAL."""

    frames_per_step: int = 4  # 12.5 decisions a second of game time
    max_steps: int = 3000  # 4 minutes of game time, longer than a half; then truncated
    jitter_frames: int = 50  # idle a random 0..N frames after a reset, so starts differ
    end_on_goal: bool = True
    # The lessons' settings (env.lessons). They make it another game than a match.
    # How many of the other team are on the pitch, keeper first, drawn from these
    # for each try. The rest are kept beside it (decision 0010).
    opponents: tuple[int, ...] = (PLAYERS_PER_TEAM,)
    # Keep men who get up from a slide from jumping off the pitch (env.slides).
    mend_slides: bool = False
    end_when_out: bool = False  # the episode is over once play stops for any reason
    # Let the men walk to a restart without asking the policy, whose stick does
    # nothing meanwhile. About half of a match is spent like that.
    skip_stoppages: bool = False
    whole_match: bool = False  # go on through half time, until the final whistle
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
        self._slides = SlideMender(ram_map)
        self._choices = self._config.opponents
        self._opponents = PLAYERS_PER_TEAM  # in this try
        self._stepper: Stepper | None = None
        self._rewards = RewardTracker(self._config.weights)
        self._passes = PassCounter()
        self._view: MatchView | None = None
        self._steps = 0
        self._stopping = 0  # decisions in a row that read phase 101
        self._stopped_at: int | None = None  # frame play stopped at, from 90' on
        self._values: Mapping[str, int] = {}  # the last sampled row

    @property
    def view(self) -> MatchView | None:
        """The match as of the last step, for hand-coded bots and logging."""
        return self._view

    def set_opponents(self, choices: Sequence[int]) -> None:
        """Draw the number of opponents from these instead, from the next reset on."""
        self._choices = tuple(choices)

    def reset(
        self, *, seed: int | None = None, options: dict[str, Any] | None = None
    ) -> tuple[FloatArray, dict[str, Any]]:
        super().reset(seed=seed)
        state = self._states[int(self.np_random.integers(len(self._states)))]
        idle = int(self.np_random.integers(self._config.jitter_frames + 1))
        self._opponents = self._choices[int(self.np_random.integers(len(self._choices)))]
        sample = self._start_match(state, idle)
        self._view = self._look(sample)
        self._rewards = RewardTracker(self._config.weights)
        self._passes = PassCounter()
        self._passes.see(self._view)
        self._steps = 0
        self._stopping = 0
        self._stopped_at = None
        return observe(self._view), {
            "state": state.stem,
            "idle_frames": idle,
            "opponents": self._opponents,
        }

    def step(self, action: np.int64) -> tuple[FloatArray, float, bool, bool, dict[str, Any]]:
        if self._stepper is None or self._view is None:
            raise RuntimeError("call reset() before step()")
        before = self._view
        stick = action_to_stick(int(action), before.side)
        try:
            if before.in_play and (words := self._lesson_writes()):
                self._stepper.write_words(words)
            sample = self._stepper.step(stick, self._config.frames_per_step)
            stuck = False
            if self._config.skip_stoppages:
                sample, stuck = self._skip_stoppage(
                    self._stepper, sample, before.phase == READY_PHASE
                )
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
                    "opponents": self._opponents,
                    "forward_passes": self._passes.forward,
                },
            )
        now = self._look(sample)
        parts = self._rewards.score(before, now)
        self._view = now
        self._passes.see(now)
        self._steps += 1
        goal = "goal" in parts or "conceded" in parts
        # The score changes on the very frame play stops, so a goal is never missed.
        out = self._config.end_when_out and before.in_play and not now.in_play
        whole = self._config.whole_match
        half_over = self._match_over(now) if whole else self._half_over(before, now)
        terminated = (goal and self._config.end_on_goal) or out or half_over
        # Every further decision would wait as long again, and hold up the other copies.
        stuck = stuck and not whole
        truncated = not terminated and (stuck or self._steps >= self._config.max_steps)
        info = {
            "score": (now.score_us, now.score_them),
            "minute": now.minute,
            "rewards": parts,
        }
        if terminated or truncated:
            info["steps"] = self._steps
            info["opponents"] = self._opponents
            info["forward_passes"] = self._passes.forward
            info["outcome"] = "stuck" if stuck else _outcome(parts, half_over, truncated)
            if whole:
                info["outcome"] = _result(now) if half_over else "time"
            info["score_us"], info["score_them"] = now.score_us, now.score_them
        return observe(now, before), float(sum(parts.values())), terminated, truncated, info

    def save_state(self, path: Path) -> None:
        """Save the match as it is now; the file is written during the next step."""
        if self._stepper is None:
            raise RuntimeError("call reset() before save_state()")
        self._stepper.save_state(path)

    def is_good_start(self, path: Path) -> bool:
        """Whether a save state comes back running, in open play and with all its men.

        Loses the match.
        """
        if self._stepper is None:
            raise RuntimeError("call reset() before is_good_start()")
        view = self._look(self._stepper.load_state(path))
        return view.in_play and not _anyone_lost(view) and self._stepper.is_running()

    def close(self) -> None:
        if self._stepper is not None:
            self._stepper.close()
            self._stepper = None
        self._view = None

    def _lesson_writes(self) -> dict[int, int]:
        words: dict[int, int] = {}
        if self._opponents < PLAYERS_PER_TEAM:
            # Every time, because they run back as soon as they are let go.
            words |= self._clearing.words(self._values, self._opponents)
        if self._config.mend_slides:
            words |= self._slides.words(self._values)
        return words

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
        try:
            return self._views.build(sample.frame, sample.values)
        except (RuntimeError, ValueError):
            # For a moment at half time, and once the match is over, no team is
            # ours. In a whole match look again next time instead of giving up.
            if not self._config.whole_match or self._view is None:
                raise
            return replace(
                self._view, frame=sample.frame, phase=sample.values["match.phase"], restart=None
            )

    def _skip_stoppage(
        self, stepper: Stepper, sample: Sample, was_ready: bool
    ) -> tuple[Sample, bool]:
        """The match once the men are ready, and whether they never got there."""
        start = sample
        patience = PATIENCE_READY if was_ready else PATIENCE
        while sample.values["match.phase"] not in (PLAY_PHASE, READY_PHASE, STOPPING_PHASE):
            waited = sample.frame - start.frame
            if waited >= LONGEST_SKIP:
                return sample, True
            # Pressed and let go in turn: the game reacts to the press.
            press = waited >= patience and waited // SKIP_FRAMES % 2 == 0
            sample = stepper.step(FIRE if press else NEUTRAL, SKIP_FRAMES)
        return sample, False

    def _match_over(self, now: MatchView) -> bool:
        if now.minute < HALF_ENDS[-1] or now.in_play:
            self._stopped_at = None
            return False
        if self._stopped_at is None:
            self._stopped_at = now.frame
        limit = WHISTLE_STOPPING if now.phase == STOPPING_PHASE else WHISTLE_STOPPED
        return now.frame - self._stopped_at >= limit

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


def _anyone_lost(view: MatchView) -> bool:
    """Whether a man is far off the pitch (env.slides), so play would wait for him."""
    return any(
        abs(m.at.x) > HALF_WIDTH + LOST or abs(m.at.y) > HALF_LENGTH + LOST
        for m in (*view.us, *view.them)
        if not m.sent_off
    )


def _result(view: MatchView) -> str:
    if view.score_us == view.score_them:
        return "draw"
    return "win" if view.score_us > view.score_them else "defeat"


def watch_entries(ram_map: RamMap) -> list[WatchEntry]:
    fields = view_fields(ram_map) + slide_fields(ram_map)
    return [WatchEntry(f.name, f.addr, f.type, f.ptr) for f in fields]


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
