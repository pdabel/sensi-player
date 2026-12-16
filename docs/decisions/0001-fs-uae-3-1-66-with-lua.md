# 0001: Use FS-UAE 3.1.66 with the Lua patch

- Date: 2026-12-16
- Status: accepted

## Context

The AI needs to read Amiga RAM every frame, inject joystick input, run faster
than real time and load save states. FS-UAE 5.0.8 alpha (Dec 2026) adds Python
plugins and an automation channel, but it is a very different codebase, its
APIs are provisional and it cannot load `.fs-uae` configs yet. Stock 3.x has no
scripting API.

## Decision

Use FS-UAE 3.1.66 built with `--enable-lua` and the experimental Lua patch from
the tetracorp guide, which was tested on 3.1.66. Replace the Lua shell with a
small GPL-2.0 C patch exposing one socket once training needs the speed.

## Consequences

- Milestones 1 and 2 need no C code.
- The Lua patch is experimental and almost undocumented.
- All emulator access stays behind `bridge/`, so moving to FS-UAE 5 later
  changes only `emulator/` and `bridge/`.
