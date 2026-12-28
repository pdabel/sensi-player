# 0012: In lesson 2 the opponents come on one by one

- Date: 2026-12-27
- Status: proposed

## Context

The first test of lesson 2 went from an empty goal straight to the full computer
team. In 45 minutes (272,000 decisions, 966 tries) the bot scored once, and it then
lost all 20 exam matches, 0-98 on goals. The lesson 1 bot also lost all 20 (0-101).
With almost no goals there is nothing to learn scoring from.

## Decision

- Tries still start from the saved moments, but only some of the other team play:
  keeper first, then in the order of the player table (defence, midfield,
  attack). The rest are kept beside the pitch as in lesson 1 (decision 0010).
- It starts with nobody. One more man comes on once the bot scored in at least half of
  its last 100 tries against the current number. The number is saved with the run.
- Half of the tries (later three in four, see below) have the current number and the rest fewer, drawn evenly, so
  goals keep coming and earlier skills are not forgotten.
- Snapshots are always tested against 1, 4, 7 or 11 men, drawn by lot from the
  same seed. Testing at the current number would make a better bot look no better.
- Play goes on after a stoppage, unlike lesson 1. Men kept aside are let go
  while play is stopped, so they can take their restarts.

## Consequences

- With few men on, the computer hardly attacks, so defending is learned late.
- Half in 100 is a guess. If it gets stuck at some number, that threshold and the
  length of a try are the first things to look at.
- The exam does not change: whole matches against all eleven.

## Later the same day

- The first run crawled at 2 to 13 decisions a second for long spells. A restart can
  hang until fire is pressed, and all copies wait for the one that hangs. The
  environment now presses fire, as a player would, also in whole matches, and gives
  up on a try after 30 s.
- Men who get up from a slide sometimes jump far off the pitch (a bug in the game). In
  the lessons, not in the exam, `env/slides.py` prevents it with a RAM write.
- `progress.csv` counts completed forward passes. They earn nothing. If the bot
  gets stuck against three or four men without passing, a small, temporary
  reward for them is the next thing to try.

## 28 December

- In an hour (410,000 decisions) the bot levelled off at 81 to 101 goals in 200 tries,
  half of them at an empty goal: about what it would get without ever beating
  the keeper. The log did not split the two; now it does.
- Only 5 of the 100 moments had us on the ball near their goal, so it rarely got to try.
  `make_states.py --near-goal` adds about 100 that do, as real save states from tries
  against the keeper alone. About half of the tries then start there.
- Three in four tries now have the current number of men, instead of half.
