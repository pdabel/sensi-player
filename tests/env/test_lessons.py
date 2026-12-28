"""Lesson 1 on the toy pitch: the other team is out of the way and a try is short."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from sensi_player.env.actions import action_index
from sensi_player.env.clearing import ASIDE_X, Clearing
from sensi_player.env.lessons import EMPTY_GOAL
from sensi_player.env.sensi_env import EnvConfig, SensiEnv
from sensi_player.env.toy_match import ToyMatch
from sensi_player.game.match_view import ViewBuilder
from sensi_player.game.ram_map import load_ram_map

Rows = Callable[..., dict[str, int]]
SHOOT = np.int64(action_index(0, 1, fire=True))
RUN_BACK = np.int64(action_index(0, -1, fire=True))


def toy(config: EnvConfig) -> SensiEnv:
    ram = load_ram_map()
    return SensiEnv(lambda: ToyMatch(ram), [Path("toy.uss")], ram, config)


def play_out(env: SensiEnv, action: np.int64) -> dict[str, object]:
    env.reset(seed=0)
    while True:
        _, _, ended, cut, info = env.step(action)
        if ended or cut:
            return info


@pytest.mark.parametrize("name", ["open_play_second_half", "their_free_kick"])  # block A, block B
def test_clears_all_eleven_and_none_of_ours(match_row: Rows, name: str) -> None:
    ram, row = load_ram_map(), match_row(name)
    views = ViewBuilder(ram)
    before = views.build(0, row)
    names = {
        ram.get(f"player{k:02d}.{axis}").addr: f"player{k:02d}.{axis}"
        for k in range(22)
        for axis in "xy"
    }
    words = Clearing(ram, views).words(row)
    after = views.build(0, {**row, **{names[a]: v for a, v in words.items()}})
    assert after.us == before.us
    assert all(m.at.x == ASIDE_X and m.at.y < 0 for m in after.them)
    assert len({m.at for m in after.them}) == 11

    words = Clearing(ram, views).words(row, staying=4)
    after = views.build(0, {**row, **{names[a]: v for a, v in words.items()}})
    assert after.them[:4] == before.them[:4]  # their keeper and the first three defenders
    assert all(m.at.x == ASIDE_X for m in after.them[4:])


def test_the_keeper_saves_unless_he_is_cleared() -> None:
    assert play_out(toy(EMPTY_GOAL), SHOOT)["outcome"] == "goal"
    guarded = replace(EMPTY_GOAL, opponents=(11,))
    assert play_out(toy(guarded), SHOOT)["outcome"] == "out"


def test_the_number_of_opponents_is_drawn_for_each_try() -> None:
    env = toy(replace(EMPTY_GOAL, opponents=(1, 4)))
    env.reset(seed=0)
    assert {env.reset()[1]["opponents"] for _ in range(30)} == {1, 4}
    env.set_opponents([7])
    assert env.reset()[1]["opponents"] == 7
    assert play_out(env, SHOOT)["opponents"] == 7


def test_other_endings() -> None:
    assert play_out(toy(EMPTY_GOAL), RUN_BACK)["outcome"] == "conceded"
    waited = play_out(toy(replace(EMPTY_GOAL, max_steps=5)), np.int64(0))
    assert waited["outcome"] == "time" and waited["steps"] == 5


def test_a_match_goes_on_when_the_ball_is_out() -> None:
    env = toy(EnvConfig(max_steps=300))
    assert play_out(env, SHOOT)["outcome"] == "time"
