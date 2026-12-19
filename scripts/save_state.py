"""Save a kick-off as an FS-UAE save state, so later matches skip the menus.

    python scripts/save_state.py --fs-uae ~/fs-uae/fs-uae kickoff --note "Brazil v CPU Italy"

FS-UAE boots. Pick the teams and who controls them (an idle second human
team, or the computer) with the mouse and joystick as usual. The moment the
players walk out to line up (match phase 102) the script saves
states/kickoff.uss, writes the note beside it as kickoff.txt, and leaves
FS-UAE running. Then start matches from it with

    python scripts/start_match.py --fs-uae ~/fs-uae/fs-uae --state kickoff

``--attach`` saves from an FS-UAE that is already running with the Lua shell
on (for example one left open by start_match.py --no-kick-off), and ``--now``
saves at once instead of waiting for the line-up. States hold the game: they
stay in the git-ignored states/ folder. See decision 0006.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import start_match as sm

from sensi_player.bridge.client import BridgeClient
from sensi_player.bridge.launcher import REPO_ROOT, LaunchConfig, launch, wait_for_port
from sensi_player.bridge.lua_shell import DEFAULT_HOST, DEFAULT_PORT, LuaShell
from sensi_player.bridge.states import state_path, wait_for_file
from sensi_player.bridge.watch import WatchEntry, write_watch
from sensi_player.game.ram_map import load_ram_map

MENU_TIMEOUT_S = 1800.0  # half an hour to click through the menus


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("name", nargs="?", default="kickoff", help="state name in states/, or a path")
    p.add_argument("--note", help="what this state holds, e.g. the teams; saved as <name>.txt")
    p.add_argument("--fs-uae", type=Path, default=Path("fs-uae"), help="patched fs-uae binary")
    p.add_argument("--config", type=Path, default=REPO_ROOT / "configs" / "sensi.fs-uae")
    p.add_argument("--ram-map", type=Path, default=REPO_ROOT / "configs" / "ram_map.yaml")
    p.add_argument("--attach", action="store_true", help="use an FS-UAE that is already running")
    p.add_argument("--now", action="store_true", help="save at once, not at the line-up")
    p.add_argument("--lineup-phase", type=int, default=sm.LINEUP_PHASE)
    p.add_argument("--timeout", type=float, default=MENU_TIMEOUT_S, help="seconds to wait")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    return p.parse_args(argv)


def save(
    client: BridgeClient,
    path: Path,
    is_alive: Callable[[], bool] = lambda: True,
) -> int:
    """Write the state and wait until it is on disk; returns its size in bytes."""
    client.save_state(path)
    return wait_for_file(path, is_alive=is_alive)


def write_note(path: Path, note: str | None) -> Path | None:
    """Keep a line saying what the state holds, since the .uss name cannot say much."""
    if not note:
        return None
    note_path = path.with_suffix(".txt")
    note_path.write_text(note.strip() + "\n")
    return note_path


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    path = state_path(args.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    proc: subprocess.Popen[bytes] | None = None
    if not args.attach:
        cfg = LaunchConfig(
            fs_uae=args.fs_uae, config=args.config, shell_port=args.port, print_every=0
        )
        proc = launch(cfg)
        wait_for_port(args.port, args.host, is_alive=lambda: proc.poll() is None)

    def alive() -> bool:
        return proc is None or proc.poll() is None

    phase = load_ram_map(args.ram_map).get(sm.PHASE_FIELD)
    entries = [WatchEntry(phase.name, phase.addr, phase.type, phase.ptr)]
    watch = write_watch(entries, REPO_ROOT / "runs" / "save_state_watch.txt")
    with LuaShell.connect(args.host, args.port) as shell:
        client = BridgeClient(shell)
        client.load_bridge(sm.BRIDGE_LUA)
        client.load_watch(watch, entries)
        if not args.now:
            print("Set up the match in FS-UAE. The state is saved when the teams line up.")
            sm.wait_for_phase(client, args.lineup_phase, args.timeout, is_alive=alive)
        size = save(client, path, is_alive=alive)
    print(f"Saved {path} ({size // 1024} KB).")
    note_path = write_note(path, args.note)
    if note_path is not None:
        print(f"Note in {note_path}.")
    print(f"Start from it with: python scripts/start_match.py --state {path.stem}")
    if proc is not None and alive():
        print("FS-UAE stays open; close it when you are done.")
        proc.wait()
    return 0


if __name__ == "__main__":
    sys.exit(main())
