"""Proximal policy optimisation: learn from a batch of play without lurching.

The policy plays for a while, then moves with better than expected results
become likelier. The clip stops one lucky batch from changing it too much.
Schulman et al., 2017 (arXiv:1707.06347); defaults follow Stable-Baselines3
unless noted.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from sensi_player.train.network import Array, IntArray, Policy, log_softmax

BoolArray = npt.NDArray[np.bool_]


@dataclass(frozen=True)
class PpoConfig:
    hidden: tuple[int, ...] = (256, 256)
    batch_size: int = 2048  # decisions between updates, over all copies of the game
    minibatch_size: int = 256
    epochs: int = 10
    learning_rate: float = 3e-4
    gamma: float = 0.995  # a goal 11 s away (139 decisions) still counts half
    gae_lambda: float = 0.95
    clip: float = 0.2
    entropy_coef: float = 0.01  # keeps it trying things; SB3 has 0
    value_coef: float = 0.5
    max_grad_norm: float = 0.5
    target_kl: float = 0.03  # stop an update early once the policy has moved this far
    reward_scale: float = 0.1  # a goal pays 10; networks learn best with numbers near 1


@dataclass
class Rollout:
    """Play from ``n`` copies of the game over ``t`` decisions; arrays are (t, n, ...)."""

    obs: Array
    actions: IntArray
    log_probs: Array
    values: Array
    rewards: Array  # as the environment paid them
    # Expected reward after a step limit cut an episode short; 0 elsewhere. A
    # goal really ends an episode, a time limit only stops us watching.
    cut_values: Array
    dones: BoolArray  # the episode ended with this decision
    last_values: Array  # (n,): value of the observation after the last decision


def advantages(rollout: Rollout, cfg: PpoConfig) -> Array:
    """Generalised advantage estimates: how much better each move did than expected."""
    rewards = rollout.rewards * cfg.reward_scale + cfg.gamma * rollout.cut_values
    out = np.zeros_like(rewards)
    running = np.zeros_like(rollout.last_values)
    next_values = rollout.last_values
    for t in reversed(range(len(rewards))):
        alive = 1.0 - rollout.dones[t].astype(np.float32)
        delta = rewards[t] + cfg.gamma * next_values * alive - rollout.values[t]
        running = delta + cfg.gamma * cfg.gae_lambda * alive * running
        out[t] = running
        next_values = rollout.values[t]
    return out


class Adam:
    """The optimiser. Its running averages are part of what a save must hold."""

    def __init__(self, params: list[Array]) -> None:
        self.steps = 0
        self.first = [np.zeros_like(p) for p in params]
        self.second = [np.zeros_like(p) for p in params]

    def step(self, params: list[Array], grads: list[Array], rate: float) -> None:
        self.steps += 1
        b1, b2, eps = 0.9, 0.999, 1e-5
        scale = rate * (1 - b2**self.steps) ** 0.5 / (1 - b1**self.steps)
        for p, g, m, v in zip(params, grads, self.first, self.second, strict=True):
            m += (1 - b1) * (g - m)
            v += (1 - b2) * (g * g - v)
            p -= np.float32(scale) * m / (np.sqrt(v) + np.float32(eps))


@dataclass(frozen=True)
class LossParts:
    loss: float
    value_loss: float
    entropy: float  # 2.89 = all 18 moves equally likely, 0 = always the same one
    kl: float  # how far the policy has moved from the one that played


def loss_and_grads(
    policy: Policy,
    obs: Array,
    actions: IntArray,
    old_log_probs: Array,
    advantage: Array,
    returns: Array,
    cfg: PpoConfig,
) -> tuple[LossParts, list[Array]]:
    """The PPO loss on one minibatch and its gradient for every parameter."""
    n = len(obs)
    rows = np.arange(n)
    logits, actor_inputs = policy.actor.forward(obs)
    logp_all = log_softmax(logits)
    p = np.exp(logp_all)
    log_ratio = logp_all[rows, actions] - old_log_probs
    ratio = np.exp(log_ratio)
    plain = ratio * advantage
    clipped = np.clip(ratio, 1 - cfg.clip, 1 + cfg.clip) * advantage
    entropy = -(p * logp_all).sum(axis=1)

    # Only the plain branch depends on the policy; where the clip wins, no gradient.
    d_logp = np.where(plain <= clipped, -plain, np.float32(0)) / n
    d_logits = -p * d_logp[:, None]
    d_logits[rows, actions] += d_logp
    d_logits += cfg.entropy_coef * p * (logp_all + entropy[:, None]) / n
    grads = policy.actor.backward(actor_inputs, d_logits.astype(np.float32))

    out, critic_inputs = policy.critic.forward(obs)
    error = out[:, 0] - returns
    d_value = (2 * cfg.value_coef / n * error)[:, None]
    grads += policy.critic.backward(critic_inputs, d_value.astype(np.float32))

    value_loss = float(np.mean(error**2))
    mean_entropy = float(entropy.mean())
    policy_loss = -float(np.minimum(plain, clipped).mean())
    loss = policy_loss - cfg.entropy_coef * mean_entropy + cfg.value_coef * value_loss
    kl = float(np.mean(ratio - 1 - log_ratio))
    return LossParts(loss, value_loss, mean_entropy, kl), grads


def limit_norm(grads: list[Array], limit: float) -> list[Array]:
    norm = float(np.sqrt(sum(float((g * g).sum()) for g in grads)))
    return grads if norm <= limit else [g * np.float32(limit / norm) for g in grads]


def update(
    policy: Policy, adam: Adam, rollout: Rollout, cfg: PpoConfig, rng: np.random.Generator
) -> LossParts:
    """Learn from one rollout, changing ``policy`` and ``adam`` in place."""
    adv = advantages(rollout, cfg)
    returns = (adv + rollout.values).reshape(-1)
    adv = adv.reshape(-1)
    obs = rollout.obs.reshape(len(adv), -1)
    actions, old = rollout.actions.reshape(-1), rollout.log_probs.reshape(-1)
    parts: list[LossParts] = []
    for _ in range(cfg.epochs):
        order = rng.permutation(len(adv))
        for start in range(0, len(order), cfg.minibatch_size):
            i = order[start : start + cfg.minibatch_size]
            a = adv[i]
            a = (a - a.mean()) / (a.std() + np.float32(1e-8))
            part, grads = loss_and_grads(policy, obs[i], actions[i], old[i], a, returns[i], cfg)
            if part.kl > 1.5 * cfg.target_kl:
                return _mean(parts or [part])
            parts.append(part)
            adam.step(policy.params, limit_norm(grads, cfg.max_grad_norm), cfg.learning_rate)
    return _mean(parts)


def _mean(parts: list[LossParts]) -> LossParts:
    n = len(parts)
    return LossParts(
        sum(p.loss for p in parts) / n,
        sum(p.value_loss for p in parts) / n,
        sum(p.entropy for p in parts) / n,
        sum(p.kl for p in parts) / n,
    )
