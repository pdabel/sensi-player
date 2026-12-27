# sensi-player
An AI driven player for Sensible Soccer on the Amiga.  Driven through the FS-UAE Amiga emulator

It has two layers: a reinforcement-learning policy that plays in real time from
game state read out of emulated RAM, and a language-model agent that sets the
policy's tactics every few seconds. See [docs/design.md](docs/design.md),
the decision records in [docs/decisions/](docs/decisions/), and the working rules in
[CLAUDE.md](CLAUDE.md).

## Status

- Milestone 1 (done): Lua bridge inside FS-UAE and a Python client that reads RAM
  and drives the joystick.
- Milestone 2 (done): ball, player, goal and score addresses found
  ([docs/ram_notes.md](docs/ram_notes.md)); match start replayed from recorded
  input; a hand-coded ball chaser that scores against an idle opponent.
- Milestone 3 (in progress): Gymnasium environment (`env/sensi_env.py`) that
  steps the emulator over named pipes; `scripts/speed_test.py` measures how fast
  it runs.

To show it off in one command, see [docs/demo.md](docs/demo.md):
`python scripts/demo.py --fs-uae /path/to/patched/fs-uae`.

## Layout

```
configs/        FS-UAE config and RAM address map
emulator/       code that runs inside FS-UAE (GPL-2.0): Lua script, later a C patch
src/sensi_player/
  bridge/       launch FS-UAE and talk to it
  game/         RAM map loader, game state, match tracker
  env/          Gymnasium environment and rewards
  bots/         hand-coded ball chaser
  train/        PPO training and evaluation
  agent/        language-model tactics agent
scripts/        RAM probe and search, match start, ball chaser
docs/           design doc and RAM notes
roms/ states/ runs/   local only, git-ignored
```

## Setup

1. Build FS-UAE 3.1.66 with Lua support: see [emulator/README.md](emulator/README.md).
2. Put your own Kickstart 1.3 ROM and Sensible Soccer International Edition
   disk images in `roms/` (names as in `configs/sensi.fs-uae`). They are git-ignored.
3. Python 3.10+:

   ```sh
   python -m venv .venv && source .venv/bin/activate
   pip install -e ".[dev]"          # add ,rl and ,agent in later milestones
   ruff check . && ruff format --check . && mypy src && pytest
   ```

4. Start the game and watch the RAM map live:

   ```sh
   python scripts/ram_probe.py --launch --fs-uae /path/to/patched/fs-uae -n ball.x -n ball.y
   ```

   Or start `fs-uae configs/sensi.fs-uae` yourself and run `ram_probe.py`
   without `--launch`. `telnet 127.0.0.1 6800` gives the raw Lua shell.

## Milestones

0. Project layout (this).
1. Emulator bridge: Python boots the game, reads ball x/y each frame, presses fire.
2. Verify the RAM map and write a hand-coded ball chaser.
3. Gymnasium environment with save-state resets and parallel instances.
4. First PPO player that beats the easiest CPU team.
5. Steerable player with a tactic vector.
6. Language-model tactics agent.

## Licence

Apache-2.0 (see [LICENSE](LICENSE)), except `emulator/`, which is GPL-2.0 because it runs inside FS-UAE.
