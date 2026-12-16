# sensi-player: working rules

An AI that plays Sensible Soccer International Edition (Amiga) in FS-UAE 3.1.66.
Design: `docs/design.md` (exported from the live design doc; edit that first).
Decisions: `docs/decisions/`. Read both before changing architecture.

## Architecture boundaries

- `emulator/` is the only code that runs inside FS-UAE. It is GPL-2.0. Nothing
  outside it may copy FS-UAE source.
- `src/sensi_player/bridge/` is the only Python package that talks to FS-UAE
  (process launch, Lua shell, later the socket). Everything else uses its API.
- `game/` turns raw RAM into typed state (`GameState`). It reads addresses only
  from `configs/ram_map.yaml`; never hard-code an address in Python.
- `env/` depends on `bridge/` and `game/`; `train/` depends on `env/`;
  `agent/` depends on `game/` (match tracker) and talks to the policy only
  through the tactic vector. No package imports from a later milestone's package.
- The language-model agent is never in the training loop (decision 0003).

## Code standards

- Python 3.10+, type hints on every public function, `mypy --strict` clean
  for `src/`.
- `ruff check` and `ruff format` clean; line length 100.
- Small modules with one job; dataclasses for state, no global mutable state.
- Every module gets tests in `tests/` mirroring its path. Tests must not need
  FS-UAE, ROMs or disk images: use recorded RAM snapshots or fakes of `bridge`.
- Docstrings say why, not what. No commented-out code.
- Units and coordinate systems are named in variable names or docstrings
  (pitch units, frames, 50 Hz PAL).

## RAM map rules

- An address is `verified: true` only after it was checked against the screen
  in the emulator, with a line in `docs/ram_notes.md` saying how.
- Record the disk image SHA-1 in `ram_map.yaml`; addresses assume A500 with
  512 KB slow RAM (`configs/sensi.fs-uae`).

## Never

- Commit Kickstart ROMs, disk images, save states or large disassembly of the
  game. `.gitignore` covers the usual extensions; check `git status` anyway.
- Commit API keys. Read them from the environment (`ANTHROPIC_API_KEY`).
- Merge with red CI.

## Workflow

- One PR per milestone step, using the PR template. Branch names:
  `m<milestone>-<topic>`, e.g. `m1-lua-bridge`.
- A significant design choice gets a decision record in `docs/decisions/`
  (copy `0000-template.md`).
- Before pushing: `ruff check . && ruff format --check . && mypy src && pytest`.
