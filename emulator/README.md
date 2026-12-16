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
   ./bootstrap && ./configure --enable-lua && make
   ```

   Set `lua_shell = 1` (already in `configs/sensi.fs-uae`) and connect with
   `telnet 127.0.0.1 6800`. A `default.lua` in the working directory loads at
   startup.

2. **Later:** a small C patch in `patches/` that exposes one socket: step N
   frames, return a RAM block, set the joystick, load a save state.

The Lua diff is not vendored here yet; check its licence before adding it.
