"""The policy and its value estimate: two small neural networks in plain NumPy.

PyTorch stopped shipping builds for Intel Macs at 2.2, which has none for
Python 3.14 either, and training has to run on one (decision 0009). Two layers
of 256 are small enough that writing out the gradients by hand is no loss.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import numpy.typing as npt

Array = npt.NDArray[np.float32]
IntArray = npt.NDArray[np.int64]


def _orthogonal(rng: np.random.Generator, rows: int, cols: int, gain: float) -> Array:
    """The usual start for PPO: directions kept apart, sizes set by ``gain``."""
    a = rng.normal(size=(max(rows, cols), min(rows, cols)))
    q, r = np.linalg.qr(a)
    q = q * np.sign(np.diag(r))
    return np.asarray(gain * (q if rows >= cols else q.T), dtype=np.float32)


class Mlp:
    """Layers with tanh between them and a plain last one.

    ``params`` alternates weights and biases and is updated in place.
    """

    def __init__(self, sizes: Sequence[int], last_gain: float, rng: np.random.Generator) -> None:
        self.params: list[Array] = []
        gains = [2**0.5] * (len(sizes) - 2) + [last_gain]
        for n_in, n_out, gain in zip(sizes[:-1], sizes[1:], gains, strict=True):
            self.params += [_orthogonal(rng, n_in, n_out, gain), np.zeros(n_out, np.float32)]

    def forward(self, x: Array) -> tuple[Array, list[Array]]:
        """The output, and each layer's input, which ``backward`` needs."""
        inputs = [x]
        layers = len(self.params) // 2
        for i in range(layers):
            x = x @ self.params[2 * i] + self.params[2 * i + 1]
            if i < layers - 1:
                x = np.tanh(x)
                inputs.append(x)
        return x, inputs

    def backward(self, inputs: list[Array], d_out: Array) -> list[Array]:
        """Gradients in the order of ``params``, from the loss's gradient at the output."""
        grads: list[Array] = []
        d = d_out
        for i in reversed(range(len(inputs))):
            grads = [inputs[i].T @ d, d.sum(axis=0), *grads]
            if i > 0:
                d = (d @ self.params[2 * i].T) * (1 - inputs[i] ** 2)
        return grads


def log_softmax(logits: Array) -> Array:
    z = logits - logits.max(axis=1, keepdims=True)
    out: Array = z - np.log(np.exp(z).sum(axis=1, keepdims=True))
    return out


class Policy:
    """Chooses among ``actions`` moves and guesses how much reward is still to come."""

    def __init__(
        self, observations: int, actions: int, hidden: Sequence[int], rng: np.random.Generator
    ) -> None:
        # A tiny last layer makes all moves equally likely at the start.
        self.actor = Mlp([observations, *hidden, actions], 0.01, rng)
        self.critic = Mlp([observations, *hidden, 1], 1.0, rng)

    @property
    def params(self) -> list[Array]:
        return self.actor.params + self.critic.params

    def values(self, obs: Array) -> Array:
        out: Array = self.critic.forward(obs)[0][:, 0]
        return out

    def sample(self, obs: Array, rng: np.random.Generator) -> tuple[IntArray, Array]:
        """A move for each row, drawn by its probability, and the log of that."""
        logp = log_softmax(self.actor.forward(obs)[0])
        noise = rng.gumbel(size=logp.shape)  # the largest logp + noise is a fair draw
        actions = np.argmax(logp + noise, axis=1)
        return actions, logp[np.arange(len(actions)), actions]

    def best(self, obs: Array) -> IntArray:
        out: IntArray = np.argmax(self.actor.forward(obs)[0], axis=1)
        return out
