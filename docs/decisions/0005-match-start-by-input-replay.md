# 0005: Start a match by replaying input recorded from a cold boot

- Date: 2026-12-16
- Status: proposed

## Context

Milestone 1 left one goal open: a script that starts a match with no hands on
the keyboard. Getting from boot to kickoff in Sensible Soccer takes a dozen
menu presses whose timing depends on disk loading, and we know almost no
menu RAM addresses to wait on. Save states would skip the menus entirely, but
FS-UAE 3.1.66's Lua patch cannot load one, and a save state is a file we may
never commit.

## Decision

Record the joystick in game port 1 once, while a person drives the menus,
and replay it on the next boot:

- `default.lua` records and replays, not the telnet shell state. It loads
  before the first frame, so its frame counter means the same emulated moment
  on every cold boot. Telnet connects later and at a variable time.
- Recording reads what the game reads (JOY1DAT and CIA-A fire), so keyboard,
  real stick and bridge input are all captured the same way. It also records
  the left mouse button (CIA-A PRA bit 6), because the Paradox cracktro on
  the cracked disk waits for a click before the game loads. Replay presses it
  with the `JOY1_FIRE_BUTTON` input event (port 0 fire / mouse 1 left).
  Keyboard keys are not recorded.
- The file is plain text, `frame up down left right fire mouse` per change, in
  `configs/match_start.inputs`. It holds no game data, so it may be committed.
- `scripts/start_match.py` replays it and waits until `match.phase` reads 100
  (normal play) before handing the emulator on.

## Consequences

- Works only if emulation from boot is deterministic: same config, same disk
  images, no warp mode while replaying (guess: FS-UAE's A500 timing is
  cycle-exact, so it should be). If a replay drifts, start_match.py times out
  rather than playing on in a menu.
- Any change to the config, Kickstart or disk images means recording again.
- Milestone 3 still needs save states for fast resets; this does not replace
  them, it only removes the hands from the first start.
- The claim above that the Lua patch cannot load a state was wrong; see
  decision 0006, which starts matches from save states instead.
