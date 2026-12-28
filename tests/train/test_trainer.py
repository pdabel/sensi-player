from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import sensi_player.train.ramp as ramp_module
import sensi_player.train.snapshots as snapshots_module
from sensi_player.env.lessons import EMPTY_GOAL
from sensi_player.train.learner import Learner, load_latest
from sensi_player.train.snapshots import read_snapshots
from sensi_player.train.trainer import Player, TrainConfig, train

MakeEnvs = Callable[..., Any]


@pytest.fixture(autouse=True)
def short_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(snapshots_module, "TEST_TRIES", 2)


def saved(folder: Path) -> Learner:
    learner = load_latest(folder)
    assert learner is not None
    return learner


def test_trains_to_the_limit_and_leaves_a_save(
    small_learner: Learner, toy_envs: MakeEnvs, tmp_path: Path
) -> None:
    config = TrainConfig(max_decisions=1100, report_every_s=0)
    train(small_learner, toy_envs, tmp_path, config, lambda: False, say=lambda _: None)
    p = saved(tmp_path).progress
    assert p.decisions == 1152 and p.updates == 18 and p.episodes >= 1
    assert (tmp_path / "progress.csv").read_text().startswith("decisions,")
    assert [s.number for s in read_snapshots(tmp_path)] == [0]
    assert (tmp_path / "progress.html").exists()


def test_adds_opponents_and_tests_against_the_same_ones(
    small_learner: Learner, toy_envs: MakeEnvs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ramp_module, "WINDOW", 1)
    monkeypatch.setattr(ramp_module, "PASS_RATE", 0.0)  # every try is good enough
    asked: list[tuple[int, ...]] = []
    envs = toy_envs(config=replace(EMPTY_GOAL, max_steps=20))
    call = envs.call

    def spy(name: str, choices: tuple[int, ...]) -> Any:
        asked.append(choices)
        return call(name, choices)

    envs.call = spy
    config = TrainConfig(max_decisions=256)
    train(
        small_learner,
        lambda: envs,
        tmp_path,
        config,
        lambda: False,
        say=lambda _: None,
        test_opponents=(1, 11),
    )
    assert asked[:4] == [(0,), (1, 11), (0,), (0, 1, 1, 1)]  # the test comes before any training
    assert saved(tmp_path).progress.opponents >= 1


def test_stopping_in_the_middle_keeps_what_was_learned(
    small_learner: Learner, toy_envs: MakeEnvs, tmp_path: Path
) -> None:
    def stop() -> bool:
        return small_learner.progress.updates >= 2 and next(looks) >= 10

    looks = iter(range(10_000))
    train(small_learner, toy_envs, tmp_path, TrainConfig(), stop, say=lambda _: None)
    assert saved(tmp_path).progress.decisions == 128


def test_starts_the_games_again_when_they_fail(
    small_learner: Learner, toy_envs: MakeEnvs, tmp_path: Path
) -> None:
    made: list[Any] = []

    def make() -> Any:
        envs = toy_envs()
        made.append(envs)
        if len(made) == 1:
            envs.step = lambda actions: (_ for _ in ()).throw(BrokenPipeError("gone"))
        return envs

    said: list[str] = []
    config = TrainConfig(max_decisions=64)
    train(small_learner, make, tmp_path, config, lambda: False, say=said.append)
    assert len(made) == 2 and any("starting them again" in line for line in said)
    assert saved(tmp_path).progress.decisions == 64


def test_gives_up_when_they_keep_failing_but_saves(small_learner: Learner, tmp_path: Path) -> None:
    def make() -> Any:
        raise OSError("no such emulator")

    with pytest.raises(OSError, match="no such emulator"):
        train(small_learner, make, tmp_path, TrainConfig(), lambda: False, say=lambda _: None)
    assert saved(tmp_path).progress.decisions == 0


def test_only_a_time_limit_counts_what_was_still_to_come(
    small_learner: Learner, toy_envs: MakeEnvs
) -> None:
    small_learner.policy.critic.params[-1][:] = 5.0  # expects something everywhere
    player = Player(toy_envs(config=replace(EMPTY_GOAL, max_steps=10)), seed=0)
    rollout, episodes = player.rollout(small_learner, lambda: False)
    assert {e.outcome for e in episodes} == {"time"} and len(episodes) == 6
    assert np.array_equal(rollout.cut_values > 0, rollout.dones)
