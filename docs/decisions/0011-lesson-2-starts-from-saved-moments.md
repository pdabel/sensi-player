# 0011: Lesson 2 starts from moments saved in real matches

- Date: 2026-12-27
- Status: proposed

## Context

Every try of lesson 1 starts at the same kick-off, so the bot may have learned
one good move from there. Against the computer it must attack and defend
from anywhere. The design doc asks for a pool of starting states.

## Decision

- `scripts/make_states.py` lets the bot play whole matches against the
  computer and saves the game every 6 to 16 seconds of open play, about a
  hundred times. A third of the stretches are played at random, for variety.
- Real save states, not positions written to RAM: speeds and the computer's plans
  fit together, and nothing in the match is tampered with.
- They are saved in fast timing, so training needs no switch. Watching a try
  from one uses fast timing too, at normal speed; whole matches are watched in exact timing.
- A try ends at the next goal or after a minute of play. Its reward is the design
  doc's table plus lesson 1's small extra reward for nearing the ball: it still has
  to learn to fetch the ball from anywhere.
- While men walk to a restart the stick does nothing, so those frames pass
  without a decision (`skip_stoppages`).
- The exam is 20 whole matches (`watch_bot.py --match`), the "done" test of milestone 4.

## Consequences

- The moments come from one save state, so from one pair of teams.
- They show the bot's own style of the day. Adding more from a better
  bot later is one command.
- They hold the game's code and stay in the git-ignored `states/` folder.
