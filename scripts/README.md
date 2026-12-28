# scripts/

- `ram_probe.py`: print the addresses in `configs/ram_map.yaml` live from a running FS-UAE, to compare with the screen. `--csv` logs every frame, `--fire` presses fire, `--launch` starts FS-UAE first. Run with `--help`.
- `start_match.py`: start a match hands-free. `--record` saves your menu presses from boot to `configs/match_start.inputs`; without it the presses replay and the script waits for normal play (decision 0005). `--state kickoff` starts from a save state instead (decision 0006).
- `save_state.py`: boot, set up a match by hand (any teams, idle or CPU opponent) and save it as `states/<name>.uss` when the teams line up.
- `ram_search.py`: find unknown addresses by dumping all RAM and narrowing candidates, like a cheat finder. See below.
- `demo.py`: one command for showing the project: boots, starts a match, runs the ball chaser and announces goals. See `docs/demo.md`.
- `find_clock.py`: find the match clock hands-off. Dumps RAM every 2 s through a whole match, then ranks every value that only moved one way by how close it runs to a 0..90 minute clock. See below.
- `ball_chaser.py`: the milestone 2 bot. Runs at the ball, dribbles at goal and shoots, through `game/state.py` and `bots/ball_chaser.py`.
- `restart_log.py`: attach to a match you play yourself and print one line per throw-in, corner, goal kick, free kick or keeper's ball as the game sets it up: kind, code, team, taker and ball position. For checking `game/restarts.py` against the screen; also writes `runs/restarts.csv`. `--phases` prints every phase change; `--dump` saves RAM at each stoppage to search for yellow and red cards.
- `fouling_bot.py`: a bot that slides into everyone, to find red cards in RAM (yellow is found: `playerNN.cards`). Plays `--matches` matches from `states/kickoff.uss` and records each foul in `runs/fouls/<session>/`: a line in `fouls.csv` with any card, RAM dumps before and after, and a save state to watch the foul again. `--stage` moves our defenders upfield when an attacker breaks, to force a straight red (decision 0007).
- `speed_test.py`: how fast the game runs for training on this machine, with 1 to 8 emulators at once. Needs `states/kickoff.uss`, and makes `states/kickoff_fast.uss` from it for fast timing; about five minutes. Saves `runs/speed/<time>.json`.
- `train.py`: train the bot; the same command starts it and carries on after a stop. Ctrl-C saves. Results and `progress.html` go in `runs/train/<run>/`. `--toy` tries the learning without the game. See `docs/training.md`.
- `watch_bot.py`: watch the bot play in a window, now or at any numbered snapshot (`--save 12`, 0 is untrained), or count its goals with `--fast`. `--list` shows the snapshots.
- `make_states.py`: play the computer and save the match every few seconds, in `states/moments/`, for lesson 2 to start its tries from.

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
- **Clock:** use `find_clock.py` instead (below); by hand it means waiting a
  game minute between filters.

## Finding the match clock with find_clock.py

Start a match with `start_match.py` and leave it running, then run
`python scripts/find_clock.py` and keep hands off. It dumps chip and slow
RAM every 100 frames for 8 real minutes (two 3-minute halves, half time and
stoppages), pressing fire if a kick-off waits more than 4 s so the idle team
cannot stall the match. Then it writes to `runs/clock/<session>/`:

- `counters.csv`: every address (words, then bytes) that moved one way in
  at least an eighth of the dumps, closest to 45 game minutes per half first.
  `ratio_to_expected` near 1 is what a minute clock should show.
- `series.csv`: the best 40 candidates' values in every dump, with frame and
  match phase, to see when each moved.

The game stores the minute as two decimal digits in separate bytes (see
`docs/ram_notes.md`), so a clock like that ranks lower than a binary one:
check `series.csv` for a word that jumps by 247 at each ten.

If the menus set another half length, pass `--half-seconds`. A run stopped
with Ctrl-C still gets analysed; `--analyse <session>` re-runs only the
analysis. The run writes about 1 MB per dump (some 240 MB).

Dumps contain the game's code: keep them in `runs/`, never commit them.
