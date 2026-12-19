"""Start a match with no hands on the keyboard, by replaying input recorded from boot.

Record once (you drive the menus):

    python scripts/start_match.py --record --fs-uae ~/fs-uae/fs-uae

FS-UAE boots; click the left mouse button to leave the cracktro, then use
the joystick (or keys mapped to it) to get to kickoff. Other keyboard keys
are not recorded. Stop touching anything once the players line up, wait two
seconds and close FS-UAE. The presses are saved to configs/match_start.inputs.

Replay (hands off):

    python scripts/start_match.py --fs-uae ~/fs-uae/fs-uae

FS-UAE boots, the recording plays, and the script waits until the match phase
reads "line-up" (102), presses fire to kick off, waits for normal play (100)
and leaves the emulator running for ram_probe.py or
ram_search.py. See decision 0005 for why this replays from a cold boot.

From a save state (faster and steadier; make one with save_state.py):

    python scripts/start_match.py --fs-uae ~/fs-uae/fs-uae --state kickoff

FS-UAE boots, the bridge restores states/kickoff.uss at once, waits a random
0 to --jitter frames so no two starts are identical, then kicks off as above.
See decision 0006.
"""

from __future__ import annotations

import argparse
import random
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from sensi_player.bridge.client import BridgeClient
from sensi_player.bridge.inputs import load_inputs, summarize
from sensi_player.bridge.joystick import FIRE
from sensi_player.bridge.launcher import REPO_ROOT, LaunchConfig, launch, wait_for_port
from sensi_player.bridge.lua_shell import DEFAULT_HOST, DEFAULT_PORT, LuaShell
from sensi_player.bridge.states import state_path
from sensi_player.bridge.watch import WatchEntry, write_watch
from sensi_player.game.ram_map import RamField, load_ram_map

BRIDGE_LUA = REPO_ROOT / "emulator" / "sensi_bridge.lua"
DEFAULT_INPUTS = REPO_ROOT / "configs" / "match_start.inputs"
PHASE_FIELD = "match.phase"
# Seen on Paul's replay, 16 Dec 2026: 0 in menus, 102 while the teams line up
# and wait for the kick-off, 100 ($64, "normal play") once the ball is kicked.
LINEUP_PHASE = 102
PLAY_PHASE = 100
KICK_FRAMES = 5  # fire held this long (50 Hz) takes the kick-off
KICK_RETRY_S = 1.0  # press again after this long without play
KICK_ATTEMPTS = 30
POLL_S = 0.25
# A restore lands on the next vsync; skip two so no sample predates it.
RESTORE_FRAMES = 2
JITTER_FRAMES = 50  # up to 1 s of waiting after a restore, 50 Hz PAL


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--record", action="store_true", help="record your menu presses instead")
    p.add_argument("--inputs", type=Path, default=DEFAULT_INPUTS)
    p.add_argument("--state", help="start from this save state (name in states/ or a path)")
    p.add_argument(
        "--jitter",
        type=int,
        default=JITTER_FRAMES,
        help="wait a random 0..N frames after restoring, so starts differ",
    )
    p.add_argument("--seed", type=int, help="seed for the jitter, to repeat a start exactly")
    p.add_argument("--fs-uae", type=Path, default=Path("fs-uae"), help="patched fs-uae binary")
    p.add_argument("--config", type=Path, default=REPO_ROOT / "configs" / "sensi.fs-uae")
    p.add_argument("--ram-map", type=Path, default=REPO_ROOT / "configs" / "ram_map.yaml")
    p.add_argument("--lineup-phase", type=int, default=LINEUP_PHASE)
    p.add_argument("--play-phase", type=int, default=PLAY_PHASE)
    p.add_argument(
        "--no-kick-off", action="store_true", help="stop at the line-up instead of kicking off"
    )
    p.add_argument("--timeout", type=float, default=300.0, help="seconds to wait for kickoff")
    p.add_argument("--exit", action="store_true", help="close FS-UAE once play starts")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    return p.parse_args(argv)


def wait_for_phase(
    client: BridgeClient,
    phase: int,
    timeout_s: float,
    is_alive: Callable[[], bool] = lambda: True,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    on_change: Callable[[int, int], None] = lambda frame, value: None,
) -> int:
    """Block until the watched phase reads ``phase``; returns that shell frame.

    ``on_change(frame, value)`` hears every new phase value, so a run that
    stalls still shows which phases the game passed through. Raises
    TimeoutError if the phase never comes, e.g. when the replay drifted out
    of step with the menus (see decision 0005).
    """
    deadline = clock() + timeout_s
    last: int | None = None
    while True:
        if not is_alive():
            raise RuntimeError("FS-UAE exited before the match started")
        sample = client.snapshot()
        if sample is not None and sample.values[PHASE_FIELD] != last:
            last = sample.values[PHASE_FIELD]
            on_change(sample.frame, last)
        if sample is not None and sample.values[PHASE_FIELD] == phase:
            return sample.frame
        if clock() >= deadline:
            seen = "nothing" if sample is None else str(sample.values[PHASE_FIELD])
            raise TimeoutError(f"{PHASE_FIELD} never read {phase} in {timeout_s:.0f} s ({seen})")
        sleep(POLL_S)


def kick_off(
    client: BridgeClient,
    play_phase: int,
    attempts: int = KICK_ATTEMPTS,
    is_alive: Callable[[], bool] = lambda: True,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    on_change: Callable[[int, int], None] = lambda frame, value: None,
) -> int:
    """Press fire about once a second until the ball is in play; returns that frame.

    Phase 102 starts while the players are still walking to their places, and
    the game ignores fire until they stand still, so one early press is lost.
    """
    last: list[int] = []

    def report_new(frame: int, value: int) -> None:
        # Each retry starts a fresh wait; report a phase only when it really changes.
        if last[-1:] != [value]:
            last.append(value)
            on_change(frame, value)

    for attempt in range(attempts):
        client.push(FIRE, KICK_FRAMES)
        try:
            return wait_for_phase(
                client, play_phase, KICK_RETRY_S, is_alive, clock, sleep, report_new
            )
        except TimeoutError:
            if attempt == attempts - 1:
                raise
    raise AssertionError("unreachable")


def restore(
    client: BridgeClient,
    path: Path,
    jitter_frames: int,
    rng: random.Random,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Restore a save state, then idle a random 0..jitter_frames frames; returns the wait.

    Restoring one state always replays the same match, frame for frame
    (guess: the game's random numbers live in RAM, so they come back too).
    Changing when the bot first touches the stick is the cheapest way to make
    every training start a little different.
    """
    client.load_state(path)
    wait = rng.randint(0, jitter_frames) if jitter_frames > 0 else 0
    client.wait_frames(RESTORE_FRAMES + wait, sleep=sleep)
    return wait


def record(args: argparse.Namespace) -> int:
    args.inputs.parent.mkdir(parents=True, exist_ok=True)
    cfg = LaunchConfig(
        fs_uae=args.fs_uae,
        config=args.config,
        shell_port=args.port,
        print_every=0,
        record_inputs=args.inputs,
    )
    print("Recording. Drive the menus to kickoff, then hands off for 2 s and close FS-UAE.")
    proc = launch(cfg)
    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        proc.wait(timeout=10)
    summary = summarize(load_inputs(args.inputs))
    print(f"Saved {args.inputs}: {summary.describe()}")
    return 0


def replay(args: argparse.Namespace) -> int:
    state = state_path(args.state) if args.state else None
    if state is not None:
        if not state.is_file():
            raise SystemExit(f"{state} not found; make it first with scripts/save_state.py")
        print(f"Starting from save state {state}")
    elif not args.inputs.exists():
        raise SystemExit(f"{args.inputs} not found; record it first with --record")
    else:
        print(f"Replaying {args.inputs}: {summarize(load_inputs(args.inputs)).describe()}")
    phase: RamField = load_ram_map(args.ram_map).get(PHASE_FIELD)
    entries = [WatchEntry(phase.name, phase.addr, phase.type, phase.ptr)]
    watch = write_watch(entries, REPO_ROOT / "runs" / "start_match_watch.txt")
    cfg = LaunchConfig(
        fs_uae=args.fs_uae,
        config=args.config,
        shell_port=args.port,
        print_every=0,
        replay_inputs=None if state is not None else args.inputs,
    )
    proc: subprocess.Popen[bytes] = launch(cfg)

    def alive() -> bool:
        return proc.poll() is None

    wait_for_port(args.port, args.host, is_alive=alive)
    with LuaShell.connect(args.host, args.port) as shell:
        client = BridgeClient(shell)
        client.load_bridge(BRIDGE_LUA)
        client.load_watch(watch, entries)
        if state is not None:
            waited = restore(client, state, args.jitter, random.Random(args.seed))
            print(f"Restored; waited {waited} extra frames.")

        def show(f: int, v: int) -> None:
            print(f"  frame {f}: {PHASE_FIELD} = {v}", flush=True)

        frame = wait_for_phase(
            client, args.lineup_phase, args.timeout, is_alive=alive, on_change=show
        )
        print(f"Teams are lined up at shell frame {frame}.")
        if not args.no_kick_off:
            frame = kick_off(client, args.play_phase, is_alive=alive, on_change=show)
            print(f"Kicked off; match is in play at shell frame {frame}.")
    if args.exit:
        proc.terminate()
        proc.wait(timeout=10)
        return 0
    print("FS-UAE stays open for ram_probe.py or ram_search.py; close it when done.")
    proc.wait()
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    return record(args) if args.record else replay(args)


if __name__ == "__main__":
    sys.exit(main())
