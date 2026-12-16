# 0004: Run the per-frame bridge in the Python client's Lua shell state

- Date: 2026-12-16
- Status: proposed

## Context

Milestone 1 needs Python to read RAM every frame and press the joystick. The
tetracorp Lua patch for FS-UAE 3.1.66 gives `default.lua` and each telnet
shell connection a separate Lua state, with no shared globals
(`libfsemu/src/emu/lua_shell.c`: `handle_client` creates a new state per
connection). It also calls `on_uae_vsync()` in every registered state, shell
states included (`src/luascript.cpp`: `uae_lua_run_handler` walks all states,
and shell states are created with flags 0). `fsuae.send_input_event()` is a
stub in the patch, so it cannot press buttons. `uae.write_config()` reaches
UAE's `cfgfile_modify`, which passes `NAME value` pairs to
`inputdevice_uaelib`, so `JOY2_FIRE_BUTTON 1` presses fire on game port 1.

## Decision

- `emulator/sensi_bridge.lua` holds all per-frame logic: sample the watch
  list, keep a bounded history, apply the wanted stick state through
  `uae.write_config` only when it changes, and play queued frame-exact steps.
- The Python client `dofile()`s it into its own shell state, so its commands
  and the per-frame hook share one `sensi` table. No files or extra sockets.
- `emulator/default.lua` loads the same file into its own state and prints
  chosen values to stdout. It never sends input.
- Python flattens `configs/ram_map.yaml` into a plain watch file
  (`name 0xADDR type` lines), because Lua inside FS-UAE cannot read YAML.
  Addresses still live only in the YAML.

## Consequences

- One telnet round trip per poll, not per frame: the bridge buffers up to
  500 frames (10 s PAL) between drains.
- If the telnet client disconnects, its state and hook go away; the client
  releases the stick first.
- A shell command holds the patch's global Lua lock, which also blocks the
  vsync hook, so commands must stay short.
- FS-UAE must be built with `CPPFLAGS=-DLUA_UNSAFE`, because the bundled Lua
  is sandboxed and otherwise lacks `dofile`, `io` and `os`.
- The C socket patch (decision 0001) can replace this later without changes
  above `bridge/`.
