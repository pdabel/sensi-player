# scripts/

- `ram_probe.py`: print the addresses in `configs/ram_map.yaml` live from a running FS-UAE, to compare with the screen. `--csv` logs every frame, `--fire` presses fire, `--launch` starts FS-UAE first. Run with `--help`.
- `start_match.py`: start a match hands-free. `--record` saves your menu presses from boot to `configs/match_start.inputs`; without it the presses replay and the script waits for normal play (decision 0005).
- `ram_search.py`: find unknown addresses by dumping all RAM and narrowing candidates, like a cheat finder. See below.
- `demo.py`: one command for showing the project: boots, starts a match, runs the ball chaser and announces goals. See `docs/demo.md`.
- `ball_chaser.py`: the milestone 2 bot. Runs at the ball, dribbles at goal and shoots, through `game/state.py` and `bots/ball_chaser.py`.
- `make_states.py` (milestone 3): build the pool of save states used by `SensiEnv.reset()`.

## Finding an address with ram_search.py

Start a match (`start_match.py`, or by hand), then in a second terminal run
`python scripts/ram_search.py`. Each `snap` dumps chip and slow RAM (1 MB) to
`runs/search/<session>/`; filters compare the newest dump with your value or
with the dump before. `hold right 50` pushes the stick for one second (50 Hz
PAL) so moves are repeatable. `save name` writes what is left as a CSV.

Recipes (words; add `--signed` for positions that can go negative):

- **Score:** `snap`, `eq 0`; score a goal; `snap`, `eq 1`; score again,
  `snap`, `eq 2`.
- **Controlled player x:** stand still: `snap`, `snap`, `same`. Then
  `hold right 25`, `snap`, `inc`; `hold left 25`, `snap`, `dec`; repeat until a
  few are left. Use `up`/`down` the same way for y.
- **Camera:** as for the player, but run far enough that the pitch scrolls;
  the camera moves with him while his screen position stays near the centre.
- **Clock:** during play `snap`, wait a game minute, `snap`, `inc`; repeat.
  During a stoppage that freezes the clock, `snap`, `snap`, `same`.

Dumps contain the game's code: keep them in `runs/`, never commit them.
