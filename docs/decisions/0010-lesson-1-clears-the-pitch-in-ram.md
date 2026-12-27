# 0010: Lesson 1 clears the other team by writing to RAM

- Date: 2026-12-27
- Status: proposed

## Context

The curriculum starts with an empty goal, and the game has no such mode.
Decision 0007 lets test scripts move players by writing their positions, never
during play.

## Decision

- In lesson 1 (`env/lessons.py`) the environment writes the positions of the
  other eleven before every decision in open play: beside the pitch, level with our own
  half. Men who were sent off walk along the same strip. The kick-off is left alone.
- This is an exception to 0007 for lessons only. `EnvConfig.clear_opponents` is
  off by default, and matches that count never use it.
- A try ends as soon as play stops. A throw-in or goal kick for a team that is
  held off the pitch would never be taken. The score changes on the same
  frame as play stops, so no goal is missed (6 goals logged in `runs/`).
- Lesson 1 adds a small reward for our nearest man getting closer to the ball,
  taken back as the ball leaves him, so it earns nothing over a round trip. On
  the toy pitch the bot otherwise kicked once and then stood still. It must stay below
  the reward for moving the ball forward, or kicking ahead costs more than it
  pays; at 0.02 against 0.01 it never learned to score.

## Consequences

- What it learns here is only a start: nobody tackles and nobody is in goal.
- Lesson 2 drops both the clearing and the extra reward.
