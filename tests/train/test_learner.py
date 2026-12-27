from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from sensi_player.train.learner import LATEST, PREVIOUS, Learner, load_latest, save_latest
from sensi_player.train.ppo import Rollout
from sensi_player.train.trainer import Player


def play(learner: Learner, toy_envs: Callable[..., object]) -> Rollout:
    return Player(toy_envs(), seed=1).rollout(learner, lambda: False)[0]  # type: ignore[arg-type]


def test_a_resumed_run_goes_on_exactly_as_if_never_stopped(
    small_learner: Learner, toy_envs: Callable[..., object], tmp_path: Path
) -> None:
    small_learner.learn(play(small_learner, toy_envs))
    small_learner.save(tmp_path / "s.npz")
    resumed = Learner.load(tmp_path / "s.npz")
    for learner in (small_learner, resumed):
        learner.learn(play(learner, toy_envs))
    assert resumed.progress == small_learner.progress and resumed.progress.updates == 2
    assert resumed.config == small_learner.config and resumed.adam.steps == small_learner.adam.steps
    for group, same in zip(
        small_learner._groups().values(), resumed._groups().values(), strict=True
    ):
        assert all(np.array_equal(a, b) for a, b in zip(group, same, strict=True))


def test_a_broken_save_falls_back_to_the_one_before(small_learner: Learner, tmp_path: Path) -> None:
    assert load_latest(tmp_path) is None
    small_learner.progress.decisions = 1
    save_latest(small_learner, tmp_path)
    small_learner.progress.decisions = 2
    save_latest(small_learner, tmp_path)
    loaded = load_latest(tmp_path)
    assert loaded is not None and loaded.progress.decisions == 2
    whole = (tmp_path / LATEST).read_bytes()
    (tmp_path / LATEST).write_bytes(whole[: len(whole) // 2])
    loaded = load_latest(tmp_path)
    assert loaded is not None and loaded.progress.decisions == 1
    (tmp_path / PREVIOUS).write_bytes(b"")
    with pytest.raises(RuntimeError, match="can be read"):
        load_latest(tmp_path)  # never a silent fresh start


def test_refuses_a_save_with_other_observations(
    small_learner: Learner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    small_learner.save(tmp_path / "s.npz")
    monkeypatch.setattr("sensi_player.train.learner.FEATURE_NAMES", ("ball.x",))
    with pytest.raises(ValueError, match="other observations"):
        Learner.load(tmp_path / "s.npz")
