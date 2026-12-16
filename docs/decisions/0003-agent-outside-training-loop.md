# 0003: Keep the language-model agent out of the training loop

- Date: 2026-12-16
- Status: accepted

## Context

The tactics agent is a language model called every few seconds. Training runs
millions of steps in warp mode across many emulators.

## Decision

Train the policy with random tactic vectors. Connect the agent only after the
policy beats the built-in CPU and measurably follows tactics (milestone 6).
Include the tactic-vector input from the first PPO run, fixed at neutral, so the
network's input size never changes.

## Consequences

- Training speed and cost are independent of the language model.
- The agent can only pick tactics the policy was trained on.
