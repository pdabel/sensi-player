from __future__ import annotations

from pathlib import Path

import numpy as np

from sensi_player.env.actions import action_index
from sensi_player.env.lessons import COMPUTER, WHOLE_MATCH
from sensi_player.env.observation import FEATURE_NAMES
from sensi_player.env.sensi_env import SensiEnv
from sensi_player.env.toy_match import ToyMatch
from sensi_player.game.ram_map import load_ram_map
from sensi_player.train.learner import Learner
from sensi_player.train.state_pool import fill_pool, on_the_ball_near_goal, pool_states


def toy(states: list[Path], config: object = WHOLE_MATCH) -> SensiEnv:
    ram = load_ram_map()
    return SensiEnv(lambda: ToyMatch(ram), states, ram, config)  # type: ignore[arg-type]


def test_saves_different_moments_and_adds_to_them(tmp_path: Path, small_learner: Learner) -> None:
    folder = tmp_path / "moments"
    for seed in (0, 1):
        env = toy([Path("toy.uss")])
        assert fill_pool(env, small_learner.policy, folder, 2, seed, wait=lambda _: None) == 2
    states = pool_states(folder)
    assert [p.stem for p in states] == ["0001", "0002", "0003", "0004"]
    env = toy(list(states), COMPUTER)
    starts = {tuple(np.round(env.reset(seed=s)[0], 3)) for s in range(12)}
    assert len(starts) >= 3


def test_throws_away_moments_that_do_not_play(tmp_path: Path, small_learner: Learner) -> None:
    env = toy([Path("toy.uss")])
    env.is_good_start = lambda path: path.stem == "0002"  # type: ignore[method-assign]
    assert fill_pool(env, small_learner.policy, tmp_path, 3, 0, wait=lambda _: None) == 1
    assert [p.stem for p in pool_states(tmp_path)] == ["0002"]


def test_a_new_lesson_starts_with_what_the_last_one_taught(small_learner: Learner) -> None:
    small_learner.policy.params[0][:] = 7
    small_learner.progress.decisions = 5
    pupil = small_learner.for_lesson("computer")
    assert (pupil.policy.params[0] == 7).all() and pupil.lesson == "computer"
    assert pupil.progress.decisions == 0 and pupil.adam.steps == 0
    pupil.policy.params[0][:] = 1
    assert (small_learner.policy.params[0] == 7).all()


def test_saves_only_the_moments_wanted(tmp_path: Path) -> None:
    class RunsUpfield:
        def sample(self, obs: np.ndarray, rng: object) -> tuple[np.ndarray, None]:
            kick_off = obs[0, FEATURE_NAMES.index("in_play")] == 0
            return np.array([action_index(0, 1, fire=bool(kick_off))]), None

    env = toy([Path("toy.uss")], COMPUTER)
    policy = RunsUpfield()
    assert (
        fill_pool(
            env,
            policy,  # type: ignore[arg-type]
            tmp_path,
            2,
            0,
            wait=lambda _: None,
            wanted=on_the_ball_near_goal,
            random_share=0.0,
        )
        == 2
    )
    for path in pool_states(tmp_path):
        start = toy([path], COMPUTER)
        start.reset(seed=0)
        assert start.view is not None and start.view.ball.y > 100
