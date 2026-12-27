# 0008: Step the emulator over named pipes from Lua

- Date: 2026-12-27
- Status: proposed

## Context

Training needs the game to run a fixed number of frames per decision and to
stand still while the policy thinks. The Lua shell cannot do that: the game
runs on between two commands. The design doc expected a C patch to FS-UAE.

The patched emulator already has what is needed. `on_uae_vsync()` is called
from the emulation thread (`src/custom.cpp`, `vsync_handler_post`), so a
blocking read inside it holds the whole machine between two frames. The build
has Lua's `io` library (`LUA_UNSAFE`), which can open a named pipe like a file.

## Decision

- `emulator/step_bridge.lua` replaces `default.lua` as the startup script when
  training. It reads orders from one named pipe and answers on another: hold a
  stick for N frames, restore a save state, quit. Each answer is one sampled
  row, in the format of `sensi.snapshot()`.
- `bridge/stepper.py` starts FS-UAE with its own pair of pipes, and
  `env/sensi_env.py` builds the Gymnasium environment on it. The Lua shell
  stays off, so instances need no port each.
- Before a restore, the script writes a marker over one of the scores and waits
  for it to go. That shows the first frame of the restored game.
- "Fast" timing (no cycle-exact A500, one frame in 20 drawn) is set again after
  every restore, because a save state brings its own timing back. Switching a
  running match can freeze the machine, so `bridge/fast_state.py` switches once,
  checks that RAM still changes, and saves a fast copy of the state to train from.
- The Lua shell bridge stays for bots, probes and anything in real time.

## Consequences

- No C patch and no rebuild. If the pipe becomes the bottleneck, something
  faster can replace it behind the `Stepper` protocol.
- The patched FS-UAE sometimes crashes while loading its startup script (2 of 8
  started together on Paul's Mac). `SensiEnv` starts another one, up to four
  times, and an emulator lost mid-match only cuts that episode short.
- If Python dies the pipe closes and the emulator exits, so none are left over.
- macOS and Linux only: Windows has no named pipes of this kind.
- Fast timing is not quite a real A500. On Paul's Mac the same moves
  soon lead to a different match, though long runs look alike. Check a trained
  policy in exact timing now and then.
- Checked on Linux with stock FS-UAE 3.1.66 (small fixes to its Lua build) and
  no game: steps are frame-exact, the machine holds between them, a restore
  takes about 20 ms. On Paul's Mac
  (i7-8569U, 4 cores, other apps open) with the real game, 27 Dec 2026, in
  decisions (4 frames) a second over 20 s with 1, 2, 4 and 6 emulators:
  exact 52, 92, 143, 152; fast 192, 278, 321, 333. Fast with 4 held 327 over
  3 minutes, with the processor throttled to about 70%. That is 1.8 days for
  50 million decisions, before the learner's own work. Use 4.
