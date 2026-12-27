"""Copies of the game to learn from, and one to watch.

Training runs the hidden, fast kind; watching runs in a window at the speed
Paul plays at, in exact A500 timing, so what he sees is the real game.
"""

from __future__ import annotations

import multiprocessing
import signal
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Any

import gymnasium as gym

from sensi_player.bridge.fast_state import fast_state_path, make_fast_state
from sensi_player.bridge.launcher import LaunchConfig
from sensi_player.bridge.stepper import FAST_CONFIG
from sensi_player.env.sensi_env import MARKER_FIELD, EnvConfig, SensiEnv, make_env, watch_entries
from sensi_player.env.toy_match import ToyMatch
from sensi_player.game.ram_map import load_ram_map

EXACT_CONFIG = "cycle_exact true gfx_framerate 1"
FAST_SHOWN_CONFIG = "cycle_exact false gfx_framerate 1"
_ALWAYS = {"lua_shell": "0", "console_debugger": "0"}
HIDDEN = {**_ALWAYS, "warp_mode": "1", "window_hidden": "1"}
SHOWN = {**_ALWAYS, "warp_mode": "0", "window_hidden": "0"}


@dataclass(frozen=True)
class Game:
    """Where the emulator and the save state are; ``state`` was saved in exact timing."""

    fs_uae: Path
    config: Path
    state: Path
    log_dir: Path
    pool: tuple[Path, ...] = ()  # moments saved in fast timing, for varied starts

    def hidden(self, name: str) -> LaunchConfig:
        return self._launch(name, HIDDEN, FAST_CONFIG)

    def shown(self) -> LaunchConfig:
        return self._launch("watch", SHOWN, EXACT_CONFIG)

    def fast_state(self) -> Path:
        """The save state for fast timing, made on first use (a few seconds)."""
        fast = fast_state_path(self.state)
        if not fast.is_file():
            ram = load_ram_map()
            marker = ram.get(MARKER_FIELD).addr
            make_fast_state(self.hidden("convert"), self.state, watch_entries(ram), marker)
        return fast

    def _launch(self, name: str, options: dict[str, str], step_config: str) -> LaunchConfig:
        return LaunchConfig(
            fs_uae=self.fs_uae,
            config=self.config,
            print_every=0,
            log_file=self.log_dir / f"{name}.log",
            extra_options=options,
            step_config=step_config,
        )


def _ignore_ctrl_c() -> None:
    """Leave Ctrl-C to the training process, which then closes the copies in order.

    The terminal sends it to every process at once. FS-UAE inherits this. In
    the training process itself it must keep working, so do nothing there:
    Gymnasium also builds a spare environment in it.
    """
    if multiprocessing.parent_process() is not None:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGHUP, signal.SIG_IGN)


def _real_env(launch: LaunchConfig, states: Sequence[Path], config: EnvConfig) -> SensiEnv:
    _ignore_ctrl_c()
    return make_env(launch, states, None, config)


def _toy_env(config: EnvConfig, states: Sequence[Path] = ()) -> SensiEnv:
    _ignore_ctrl_c()
    ram = load_ram_map()
    return SensiEnv(lambda: ToyMatch(ram), states or [Path("toy.uss")], ram, config)


def training_envs(
    game: Game | None, copies: int, config: EnvConfig
) -> gym.vector.VectorEnv[Any, Any, Any]:
    """``copies`` games in a process each; ``game`` None means the toy one."""
    fns: list[Callable[[], SensiEnv]]
    if game is None:
        fns = [partial(_toy_env, config)] * copies
    else:
        states = game.pool or (game.fast_state(),)
        fns = [partial(_real_env, game.hidden(f"copy{i}"), states, config) for i in range(copies)]
    return gym.vector.AsyncVectorEnv(fns, autoreset_mode=gym.vector.AutoresetMode.SAME_STEP)


def single_env(game: Game | None, config: EnvConfig, show: bool) -> SensiEnv:
    if game is None:
        return _toy_env(config)
    if not show:
        return _real_env(game.hidden("test"), game.pool or (game.fast_state(),), config)
    if game.pool:
        # Saved in fast timing, and changing that in the middle of a match can freeze it.
        launch = replace(game.shown(), step_config=FAST_SHOWN_CONFIG)
        return _real_env(launch, game.pool, config)
    return _real_env(game.shown(), (game.state,), config)
