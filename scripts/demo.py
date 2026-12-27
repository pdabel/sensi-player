"""Show the project in one command: boot the game, start a match, let the ball chaser play.

    python scripts/demo.py --fs-uae ~/fs-uae/fs-uae

or set SENSI_FS_UAE once and run plain ``python scripts/demo.py``. FS-UAE
boots, the recorded menu presses (configs/match_start.inputs, made with
``start_match.py --record``) take the game to kick-off, and the milestone 2
ball chaser takes over joystick port 1. Goals (with the game minute), half
time and full time are announced in the terminal. The bot stops by itself at
full time, or when you close the FS-UAE window, press Ctrl-C, or
``--seconds`` run out. ``--attach`` skips the boot and plays in a match you
already started yourself. ``--state kickoff`` starts from a save state made
with save_state.py instead of replaying the menu presses (decision 0006).
See docs/demo.md for what to say while it runs.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import os
import random
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol, TextIO

import ball_chaser as bc
import start_match as sm

from sensi_player.bots.ball_chaser import BallChaser, ChaserConfig
from sensi_player.bridge.client import BridgeClient, Sample
from sensi_player.bridge.launcher import REPO_ROOT, LaunchConfig, launch, wait_for_port
from sensi_player.bridge.lua_shell import DEFAULT_HOST, DEFAULT_PORT, LuaShell, LuaShellError
from sensi_player.bridge.states import state_path
from sensi_player.bridge.watch import write_watch
from sensi_player.game.ram_map import load_ram_map
from sensi_player.game.state import game_minute

CHUNK_S = 1.0  # the bot plays in slices this long so goals show up within a second
FULL_TIME_MINUTE = 90
# Paul, 19 Dec 2026: the clock shows 90 for a whole game minute of play
# before the final whistle. So full time is the half-over phase after 90',
# or play stopped for longer than any restart takes. The slowest is a free
# kick with a card: up to 10 s (docs/ram_notes.md, 27 Dec 2026).
FULL_TIME_STOPPED_S = 15.0
HALF_TIME_PHASE = 101  # seen with the clock held at 45 (docs/ram_notes.md, 19 Dec 2026)


class SnapshotClient(Protocol):
    def snapshot(self) -> Sample | None: ...


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument(
        "--fs-uae",
        type=Path,
        default=Path(os.environ.get("SENSI_FS_UAE", "fs-uae")),
        help="Lua-patched fs-uae binary (default: $SENSI_FS_UAE, else fs-uae on PATH)",
    )
    p.add_argument("--attach", action="store_true", help="use an FS-UAE already in a match")
    p.add_argument("--inputs", type=Path, default=sm.DEFAULT_INPUTS)
    p.add_argument("--state", help="start from this save state instead of the menu presses")
    p.add_argument("--config", type=Path, default=REPO_ROOT / "configs" / "sensi.fs-uae")
    p.add_argument("--ram-map", type=Path, default=REPO_ROOT / "configs" / "ram_map.yaml")
    p.add_argument("--seconds", type=float, help="stop after this long (default: never)")
    p.add_argument(
        "--log",
        type=Path,
        default=REPO_ROOT / "runs" / "demo_phases.csv",
        help="CSV of every change of game minute or match phase",
    )
    p.add_argument("--timeout", type=float, default=300.0, help="seconds to wait for kick-off")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    return p.parse_args(argv)


def our_score(sample: Sample) -> tuple[int, int] | None:
    """Score as (bot, opponent), or None while the bot's team can't be told.

    The bot's team block changes at half time, so this asks every time.
    """
    try:
        side = bc.human_side(sample)
    except RuntimeError:
        return None
    them = "b" if side == "a" else "a"
    return sample.values[f"score.team_{side}"], sample.values[f"score.team_{them}"]


def play_match(
    client: SnapshotClient,
    play_slice: Callable[[float], object],
    seconds: float | None = None,
    is_alive: Callable[[], bool] = lambda: True,
    report: Callable[[str], None] = print,
    clock: Callable[[], float] = time.monotonic,
    trace: Callable[[Sample], None] = lambda sample: None,
) -> tuple[int, int] | None:
    """Let the bot play in short slices, announcing goals, half time and full time.

    ``trace`` sees every sample, so a run can log how the phase and clock end
    the match. Returns the last score. Stops at full time, when ``seconds`` pass, on
    Ctrl-C, or when the emulator exits or its shell goes away.
    """
    end = None if seconds is None else clock() + seconds
    score: tuple[int, int] | None = None
    said_half_time = False
    stopped_since: float | None = None
    while (end is None or clock() < end) and is_alive():
        try:
            play_slice(CHUNK_S)
            sample = client.snapshot()
        except (OSError, LuaShellError, KeyboardInterrupt):
            break
        if sample is None:
            continue
        trace(sample)
        minute = game_minute(sample.values)
        phase = sample.values.get(sm.PHASE_FIELD)
        stamp = "" if minute is None else f"{minute:>2}'  "
        now = our_score(sample)
        if now is not None:
            if score is not None and now != score:
                scorer = "Ball chaser scores!" if now[0] > score[0] else "Opponent scores."
                report(f"{stamp}{scorer}  Ball chaser {now[0]} - {now[1]} opponent")
            score = now
        if phase == HALF_TIME_PHASE and not said_half_time:
            said_half_time = True
            report(f"{stamp}Half time.")
        if minute is None or minute < FULL_TIME_MINUTE or phase == sm.PLAY_PHASE:
            stopped_since = None
            continue
        if stopped_since is None:
            stopped_since = clock()
        if phase == HALF_TIME_PHASE or clock() - stopped_since >= FULL_TIME_STOPPED_S:
            report(f"{stamp}Full time.")
            break
    return score


class ChangeLog:
    """Writes a CSV row whenever the game minute or match phase changes."""

    def __init__(self, out: TextIO) -> None:
        self.writer = csv.writer(out)
        self.writer.writerow(["frame", "minute", "phase"])
        self.last: tuple[int | None, int | None] | None = None

    def __call__(self, sample: Sample) -> None:
        now = (game_minute(sample.values), sample.values.get(sm.PHASE_FIELD))
        if now != self.last:
            self.last = now
            self.writer.writerow([sample.frame, *("" if v is None else v for v in now)])


def start_emulator(args: argparse.Namespace) -> subprocess.Popen[bytes]:
    """Boot FS-UAE with the recorded menu presses and wait for its Lua shell."""
    if args.state:
        state = state_path(args.state)
        if not state.is_file():
            raise SystemExit(f"{state} not found. Make it once with scripts/save_state.py.")
    elif not args.inputs.exists():
        raise SystemExit(
            f"{args.inputs} not found. Record the menu presses once with\n"
            f"  python scripts/start_match.py --record --fs-uae {args.fs_uae}"
        )
    cfg = LaunchConfig(
        fs_uae=args.fs_uae,
        config=args.config,
        shell_port=args.port,
        print_every=0,
        replay_inputs=None if args.state else args.inputs,
    )
    how = "loading a save state" if args.state else "replaying the menu presses"
    print(f"Booting the Amiga ({args.fs_uae}) and {how}...")
    proc = launch(cfg)
    wait_for_port(args.port, args.host, is_alive=lambda: proc.poll() is None)
    return proc


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    ram_map = load_ram_map(args.ram_map)
    proc = None if args.attach else start_emulator(args)

    def alive() -> bool:
        return proc is None or proc.poll() is None

    entries = bc.watch_entries(ram_map)
    watch = write_watch(entries, REPO_ROOT / "runs" / "demo_watch.txt")
    bot = BallChaser(ChaserConfig())
    args.log.parent.mkdir(parents=True, exist_ok=True)
    with args.log.open("w", newline="") as log, LuaShell.connect(args.host, args.port) as shell:
        client = BridgeClient(shell)
        client.load_bridge(bc.BRIDGE_LUA)
        client.load_watch(watch, entries)
        try:
            if not args.attach:
                if args.state:
                    sm.restore(client, state_path(args.state), sm.JITTER_FRAMES, random.Random())
                sm.wait_for_phase(client, sm.LINEUP_PHASE, args.timeout, is_alive=alive)
                print("Teams are lined up. Kicking off...")
                sm.kick_off(client, sm.PLAY_PHASE, is_alive=alive)
            print("The ball chaser has the joystick until full time. Ctrl-C stops it early.")
            score = play_match(
                client,
                lambda s: bc.play(client, bot, "auto", ram_map, s),
                seconds=args.seconds,
                is_alive=alive,
                trace=ChangeLog(log),
            )
        except KeyboardInterrupt:
            score = None
        finally:
            with contextlib.suppress(OSError, LuaShellError):
                client.release()
    if score is not None:
        print(f"Final: ball chaser {score[0]} - {score[1]} opponent")
    if proc is not None and alive():
        print("FS-UAE stays open; close it when you are done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
