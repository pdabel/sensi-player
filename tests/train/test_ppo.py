from __future__ import annotations

import numpy as np
import pytest

from sensi_player.train.network import Policy, log_softmax
from sensi_player.train.ppo import (
    Adam,
    PpoConfig,
    Rollout,
    advantages,
    limit_norm,
    loss_and_grads,
    update,
)


def test_gradients_match_the_slope_of_the_loss() -> None:
    rng = np.random.default_rng(0)
    policy = Policy(5, 4, (8, 8), rng)
    for net in (policy.actor, policy.critic):  # double precision, or rounding hides the slope
        net.params = [p + rng.normal(size=p.shape) * 0.3 for p in net.params]
    obs = rng.normal(size=(16, 5))
    actions = rng.integers(0, 4, 16)
    old = log_softmax(policy.actor.forward(obs)[0])[np.arange(16), actions]
    old = old + rng.normal(size=16) * 0.2  # so that the clip bites for some
    args = (policy, obs, actions, old, rng.normal(size=16), rng.normal(size=16), PpoConfig())
    _, grads = loss_and_grads(*args)
    for param, grad in zip(policy.params, grads, strict=True):
        for _ in range(4):
            i = tuple(rng.integers(0, size) for size in param.shape)
            was = param[i]
            param[i] = was + 1e-5
            up = loss_and_grads(*args)[0].loss
            param[i] = was - 1e-5
            down = loss_and_grads(*args)[0].loss
            param[i] = was
            assert grad[i] == pytest.approx((up - down) / 2e-5, abs=1e-6)


def rollout_of(rewards: list[float], dones: list[bool], cut: list[float], last: float) -> Rollout:
    n = len(rewards)

    def column(values: list[float]) -> np.ndarray:
        return np.array(values, np.float32)[:, None]

    return Rollout(
        obs=np.zeros((n, 1, 3), np.float32),
        actions=np.zeros((n, 1), np.int64),
        log_probs=column([0.0] * n),
        values=column([0.0] * n),
        rewards=column(rewards),
        cut_values=column(cut),
        dones=np.array(dones)[:, None],
        last_values=np.array([last], np.float32),
    )


def test_advantages_look_ahead_but_not_past_the_end_of_a_try() -> None:
    cfg = PpoConfig(gamma=0.5, gae_lambda=1.0, reward_scale=1.0)
    adv = advantages(rollout_of([0, 8, 0, 4], [False, True, False, False], [0] * 4, 16), cfg)
    assert adv[:, 0].tolist() == [4, 8, 6, 12]


def test_a_try_cut_short_counts_what_was_still_to_come() -> None:
    cfg = PpoConfig(gamma=0.5, gae_lambda=1.0, reward_scale=1.0)
    adv = advantages(rollout_of([1], [True], [10], 99), cfg)
    assert adv[0, 0] == 6


def test_limit_norm() -> None:
    assert limit_norm([np.array([3.0]), np.array([4.0])], 1.0)[1][0] == pytest.approx(0.8)
    assert limit_norm([np.array([0.3])], 1.0)[0][0] == 0.3


def test_learns_which_move_pays() -> None:
    rng = np.random.default_rng(0)
    cfg = PpoConfig(hidden=(16,), learning_rate=3e-3, minibatch_size=64)
    policy = Policy(3, 4, cfg.hidden, rng)
    adam = Adam(policy.params)
    obs = np.zeros((256, 1, 3), np.float32)
    for _ in range(15):
        actions, logp = policy.sample(obs[:, 0], rng)
        update(
            policy,
            adam,
            Rollout(
                obs=obs,
                actions=actions[:, None],
                log_probs=logp[:, None],
                values=policy.values(obs[:, 0])[:, None],
                rewards=(actions == 2).astype(np.float32)[:, None] * 10,
                cut_values=np.zeros((256, 1), np.float32),
                dones=np.ones((256, 1), np.bool_),
                last_values=np.zeros(1, np.float32),
            ),
            cfg,
            rng,
        )
    assert np.mean(policy.sample(obs[:, 0], rng)[0] == 2) > 0.9
