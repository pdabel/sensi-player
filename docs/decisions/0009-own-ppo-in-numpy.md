# 0009: Write PPO in NumPy instead of using Stable-Baselines3

- Date: 2026-12-27
- Status: proposed

## Context

The design doc planned Stable-Baselines3 2.9 with PyTorch. The game, and so the
training, runs on Paul's Intel Mac with Python 3.14. PyTorch's last build for
Intel Macs is 2.2.2, for Python 3.12 at most, and SB3 needs PyTorch 2.3 or newer
since version 2.5 (2.8 for SB3 2.9). It would take an old Python, NumPy 1 and
SB3 2.4 beside the current setup.

The networks are small: 100 inputs, two layers of 256, 18 moves. Paul also
wants to stop and resume at will, and an SB3 save leaves out the state of the
random generators.

## Decision

- `train/network.py` and `train/ppo.py` implement the two networks, their
  gradients, Adam and PPO in NumPy, with SB3's defaults where they fit.
- A save (`train/learner.py`) holds all of it, including the optimiser and the
  random generator, and is written so that a power cut cannot spoil it.
- Games run in Gymnasium's `AsyncVectorEnv`, one process each.
- Progress goes to CSV files and one HTML page instead of TensorBoard.

## Consequences

- Nothing to install but NumPy and Gymnasium.
- We own the learning code. Tests compare every gradient with the slope of the
  loss, check that a resumed run is identical to one never stopped, and the whole
  thing learned to score on a toy pitch (`--toy`) in 100,000 to 200,000 decisions.
- A much bigger network, or learning from pixels, would need PyTorch and
  another machine.
