# emulator/

Everything that runs inside FS-UAE lives here. FS-UAE is GPL-2.0, so code in
this folder is GPL-2.0 too. The rest of the repository is Apache-2.0 and talks
to this code only over a socket or the Lua shell.

## Plan (see docs/design.md, "FS-UAE hooks")

1. **Now:** FS-UAE 3.1.66 built with the experimental Lua patch from the
   [tetracorp guide](https://tetracorp.github.io/guide/amiga-emulator-lua.html):

   ```sh
   git clone https://github.com/FrodeSolheim/fs-uae.git
   cd fs-uae && git checkout v3.1.66
   git apply /path/to/fs-uae-lua.diff     # from the tetracorp guide
   ./bootstrap && ./configure --enable-lua CPPFLAGS="-DLUA_UNSAFE" && make
   ```

   On macOS (clang, tested on an Intel Mac with Homebrew deps
   `autoconf automake libtool pkg-config gettext glib libpng sdl2 freetype libmpeg2`)
   the 2016-era C++ needs older rules:

   ```sh
   ./configure --enable-lua CPPFLAGS="-DLUA_UNSAFE" \
     CXXFLAGS="-g -O2 -std=gnu++14 -Wno-c++11-narrowing -Wno-register"
   ```

   On macOS with Homebrew SDL 2.32 and a USB HID joystick plugged in, FS-UAE
   crashes at startup inside SDL's HIDAPI driver. Run it with
   `SDL_JOYSTICK_HIDAPI=0` (the Python launcher sets this for you).

   With that setting macOS sticks go through SDL's GameController driver, which
   reports up as a positive Y axis. FS-UAE's fallback mapping expects the
   opposite, so a stick it does not know plays with up and down swapped. The
   fix is a mapping file in `configs/controllers/`; the one for the Mayflash
   F101 says how the numbers were worked out. To add a stick, start FS-UAE once
   and take the file name from the `config name` lines in `fs-uae.log.txt`.

   The patch prints `lua: got line: ...` for every shell command, which buries
   our own output. Remove it before `make` (BSD sed on macOS; drop the `''`
   on Linux):

   ```sh
   sed -i '' '/lua: got line/d' libfsemu/src/emu/lua_shell.c
   ```

   `LUA_UNSAFE` matters: FS-UAE's bundled Lua 5.2 is sandboxed, and without
   it `dofile`, `io` and `os` do not exist (`lua/src/linit.c`,
   `lua/src/lbaselib.c`). The bridge needs all three.

   Set `lua_shell = 1` (already in `configs/sensi.fs-uae`) and connect with
   `telnet 127.0.0.1 6800`. A `default.lua` in the working directory loads at
   startup; the Python launcher instead passes `--uae_lua=emulator/default.lua`.

2. **Later:** a small C patch in `patches/` that exposes one socket: step N
   frames, return a RAM block, set the joystick, load a save state.

The Lua diff is not vendored here yet; check its licence before adding it.

## Files

- `sensi_bridge.lua`: per-frame RAM sampling and joystick input. The Python
  client loads it into its Lua shell state with `dofile()` (decision 0004).
- `sensi_bridge.lua` also dumps memory to a file (`sensi.dump`, for
  `scripts/ram_search.py`) and records or replays port 1 joystick input from
  boot (decision 0005).
- `sensi_bridge.lua` saves and restores FS-UAE save states through
  `uae.write_config("statefile <path>")` and the quick save event
  (decision 0006).
- `sensi_bridge.lua` can write words to RAM (`sensi.poke`), for staging a
  situation to test (decision 0007).
- `step_bridge.lua`: startup script for training. Runs the emulator N frames at
  a time on orders from Python over named pipes, and holds it in between
  (decision 0008).
- `default.lua`: startup script. With `SENSI_RECORD` or `SENSI_REPLAY` set it
  records or replays input from the first frame. Loads `sensi_bridge.lua`, reads the watch
  file (`SENSI_WATCH`, default `runs/ram_watch.txt`) and prints values such as
  `sensi: frame=50 ball.x=... ball.y=...` to stdout.

All are tested under a stock Lua 5.2 (FS-UAE 3.1.66 bundles 5.2.1) with a fake
`uae` table: `tests/emulator/`. Install `lua5.2` to run those tests.

## Checked in FS-UAE (16 Dec 2026, Linux, built-in AROS ROM, no game)

- The patch applies cleanly to v3.1.66 and builds with the line above.
- `--uae_lua=<file>` loads `default.lua`, which prints each frame.
- The Python client connects, `dofile()`s the bridge into its shell state,
  and reads sampled rows every frame.
- `JOY2_*` events reach game port 1: JOY1DAT bits 0/1/8/9 follow the four
  directions and CIA-A PRA bit 7 goes low on fire.
- `uae.peek_u16()` does not decode custom chip or CIA registers (it returned
  `$FFFF` for CIA-A). Use it for RAM only; `uae.read_u16()`/`read_u8()` read
  hardware registers.

Still to check with the game: the slow RAM addresses in `ram_map.yaml`.
