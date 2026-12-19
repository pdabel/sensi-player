# 0006: Start matches from FS-UAE save states

- Date: 2026-12-19
- Status: proposed

## Context

Replaying menu presses from a cold boot (decision 0005) works, but it is
fragile: a 5-frame title click gets missed if the boot runs a little slow,
and an idle second team cannot be set up because the recorder only reads
port 1. It also costs a minute of boot per start, and training will reset
thousands of times. The teams themselves matter less: one matchup is enough
to start training, and a few saved matchups later stop the policy leaning on
one team's player stats.

Decision 0005 assumed the 3.1.66 Lua patch cannot load a state. Reading the
3.1.66 source shows it can, without changing the emulator:

- The patch's `uae.write_config(line)` calls UAE's `cfgfile_modify`
  (`src/luascript.cpp`), the same call the bridge already uses for the
  joystick.
- `statefile <path>` sets the file quick save and quick restore use, and if
  the file exists it starts a restore at the next vsync (`src/cfgfile.cpp`,
  `cfgfile_parse_host`).
- `SPC_STATESAVE 1` is the quick save input event (`src/inputevents.def`);
  with slot 0 it writes to exactly the `statefile` path
  (`src/savestate.cpp`, `savestate_quick`).

## Decision

- `sensi_bridge.lua` (version 3) gets `sensi.load_state(path)` and
  `sensi.save_state(path)`. Saving deletes the old file first, because
  naming an existing file restores it. Loading releases the stick and sends
  every input again on the next frame.
- `BridgeClient.save_state`, `load_state` and `wait_frames`, plus
  `bridge/states.py` for paths (bare names go in `states/`; no spaces or
  quotes, which UAE's option parser would split on).
- `scripts/save_state.py` boots FS-UAE, lets a person set up the match with
  any teams and controllers, and saves `states/<name>.uss` when the teams
  line up (phase 102), with an optional note in `<name>.txt`.
- `start_match.py --state <name>` and `demo.py --state <name>` boot, restore
  the state as soon as the Lua shell answers, wait a random 0 to 50 frames,
  then kick off as before.

## Consequences

- No more timing-dependent menu replay, and the opponent (idle or CPU) is
  whatever the state was saved with. Input replay stays for whoever has no
  state yet.
- Checked on Paul's Mac, 19 Dec 2026: save_state.py saved a kick-off and
  start_match.py --state restored it and started the match at kick-off. If a
  later build stops restoring through `statefile`, the fallback is the numbered quick slots
  (`SPC_STATERESTORE1` to `9`, files `Saved State N.uss` in FS-UAE's
  `Save States/<config name>/` folder).
- One state replays the same match frame for frame (guess: the game's random
  numbers are in RAM). The random wait before kick-off is the only variation
  for now; a pool of states (kick-offs, attacks, defending) comes with the
  training environment in milestone 4.
- States hold the game's code and the absolute disk image paths of the
  machine that saved them, so they stay in the git-ignored `states/` folder
  and a training machine makes its own.
- The same calls give fast resets inside one emulator process for
  milestone 4: restore takes a frame, not a boot.
