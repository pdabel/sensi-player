# Demo: what sensi-player can do so far

A short guide for showing the project to someone, as of milestone 2
(December 2026).

## Run it

Once per machine: build FS-UAE with Lua ([emulator/README.md](../emulator/README.md)),
put the ROM and disks in `roms/`, and record the menu presses with
`python scripts/start_match.py --record`. Then:

```sh
source .venv/bin/activate
export SENSI_FS_UAE=~/fs-uae/fs-uae     # your Lua-patched build
python scripts/demo.py
```

The Amiga boots, the menus click through by themselves, the teams line up,
the bot kicks off and plays. Goals show up in the terminal with the game
minute, then half time and full time, where the bot lets go of the stick.
Ctrl-C stops it early. Every change of game minute and match phase goes to
`runs/demo_phases.csv`, which shows how the game signals full time. If you would rather pick the teams on screen,
start a match by hand and run `python scripts/demo.py --attach` at kick-off.

Who the bot plays against depends on the recording. It has only been shown
to score against a second human team that stands still; against the computer
it is untested and will probably struggle.

## What has been built, in plain words

**The goal.** A computer player for Sensible Soccer, the 1992 Amiga football
game, playing the real game in an emulator. Later it gets two brains: a
fast neural network that moves the stick 12 times a second, and a language
model (Claude) that watches the match and changes tactics every few seconds,
like a manager shouting from the touchline.

**Step 1: a way in.** The game runs in FS-UAE, an Amiga emulator. We built
it with a small scripting add-on (Lua) and wrote a bridge, so a Python
program can read the Amiga's memory 50 times a second and press joystick
directions and fire, without touching the game itself.

**Step 2: learning to read the game.** The game never says where the ball
is; it just keeps numbers in memory. Like a cheat finder, we took snapshots
of all 1 MB of memory, moved a player, and narrowed down which numbers moved
with him. That found the ball, all 22 players, the goals, the scores and
the phase of play (kick-off, in play, half time) and the match clock. Each address is checked against the
screen before we trust it ([ram_notes.md](ram_notes.md)).

**Step 2, continued: hands-free start.** Menus are recorded once from a cold
boot and replayed, so a match starts with no one at the keyboard.

**The ball chaser.** A hand-written bot, no learning yet: run at the ball,
dribble towards goal, shoot when close. It scored twice against a team that
stood still, which was the test for milestone 2. It is the baseline that the
learning player has to beat.

## What comes next

1. Wrap the game as a training environment that resets itself and runs
   many copies at once.
2. Train a neural-network player until it beats the easiest computer team.
3. Let it take tactics (press high, play wide, keep it tight), then hand
   those to Claude as the manager.

## Things worth pointing out

- Everything is read from memory, not from the picture on screen, which is
  why it can run much faster than a human could watch (decision 0002).
- The language model is never in the fast loop: it only sets tactics, so
  its few seconds of thinking never cost a missed tackle (decision 0003).
