"""A learner small enough to train in a blink, on the toy pitch in this process."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import gymnasium as gym
import pytest

from sensi_player.env.lessons import EMPTY_GOAL
from sensi_player.env.sensi_env import EnvConfig, SensiEnv
from sensi_player.env.toy_match import ToyMatch
from sensi_player.game.ram_map import load_ram_map
from sensi_player.train.learner import Learner
from sensi_player.train.ppo import PpoConfig

Envs = gym.vector.VectorEnv[Any, Any, Any]


@pytest.fixture
def toy_envs() -> Callable[..., Envs]:
    def make(copies: int = 2, config: EnvConfig = EMPTY_GOAL) -> Envs:
        ram = load_ram_map()

        def one() -> SensiEnv:
            return SensiEnv(lambda: ToyMatch(ram), [Path("toy.uss")], ram, config)

        return gym.vector.SyncVectorEnv(
            [one] * copies, autoreset_mode=gym.vector.AutoresetMode.SAME_STEP
        )

    return make


@pytest.fixture
def small_learner() -> Learner:
    return Learner.new("empty-goal", PpoConfig(hidden=(16,), batch_size=64, minibatch_size=32))
