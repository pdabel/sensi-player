"""Print RAM map values live from a running FS-UAE, to check them against the screen.

Usage (FS-UAE already running with lua_shell = 1):

    python scripts/ram_probe.py                       # every field, once a second
    python scripts/ram_probe.py -n camera.x -n team_a.ctrl_x --every 1
    python scripts/ram_probe.py --csv runs/probe.csv  # log every frame to a file
    python scripts/ram_probe.py --launch --fs-uae ~/fs-uae/fs-uae

Unverified fields are marked with ``?`` in the header, conflicting ones with
``!``. Write what you saw into docs/ram_notes.md before flipping ``verified``.
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TextIO

from sensi_player.bridge.client import BridgeClient, Sample
from sensi_player.bridge.joystick import FIRE
from sensi_player.bridge.launcher import REPO_ROOT, LaunchConfig, launch, wait_for_port
from sensi_player.bridge.lua_shell import DEFAULT_HOST, DEFAULT_PORT, LuaShell
from sensi_player.bridge.watch import WatchEntry, write_watch
from sensi_player.game.ram_map import RamField, load_ram_map

BRIDGE_LUA = REPO_ROOT / "emulator" / "sensi_bridge.lua"
DEFAULT_WATCH = REPO_ROOT / "runs" / "ram_watch.txt"
POLL_S = 0.2  # telnet poll period; the Lua side buffers every frame in between


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--ram-map", type=Path, default=REPO_ROOT / "configs" / "ram_map.yaml")
    p.add_argument("--watch-file", type=Path, default=DEFAULT_WATCH)
    p.add_argument("-n", "--name", action="append", dest="names", help="field to show")
    p.add_argument("--every", type=int, default=50, help="print every N frames (50 = 1 s PAL)")
    p.add_argument("--frames", type=int, default=0, help="stop after N frames; 0 runs until ^C")
    p.add_argument("--csv", type=Path, help="write every sampled frame here")
    p.add_argument("--fire", action="store_true", help="press fire for 5 frames at start")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--launch", action="store_true", help="start FS-UAE first")
    p.add_argument("--fs-uae", type=Path, default=Path("fs-uae"), help="patched fs-uae binary")
    p.add_argument("--config", type=Path, default=REPO_ROOT / "configs" / "sensi.fs-uae")
    args = p.parse_args(argv)
    if args.every < 1:
        p.error("--every must be at least 1")
    return args


def watch_entries(fields: Sequence[RamField]) -> list[WatchEntry]:
    return [WatchEntry(name=f.name, addr=f.addr, type=f.type, ptr=f.ptr) for f in fields]


def header(fields: Sequence[RamField]) -> str:
    def mark(f: RamField) -> str:
        return "!" if f.conflict else "" if f.verified else "?"

    return "frame " + " ".join(f"{f.name}{mark(f)}" for f in fields)


def format_sample(sample: Sample, fields: Sequence[RamField]) -> str:
    cells = []
    for f in fields:
        v = sample.values[f.name]
        cells.append(f"{v:#x}" if f.type in ("u32", "s32") else str(v))
    return f"{sample.frame} " + " ".join(cells)


def run(
    client: BridgeClient,
    fields: Sequence[RamField],
    every: int,
    max_frames: int,
    out: TextIO,
    csv_out: TextIO | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Poll the bridge, print every ``every``-th frame; returns frames seen."""
    names = [f.name for f in fields]
    writer = csv.writer(csv_out) if csv_out is not None else None
    if writer is not None:
        writer.writerow(["frame", *names])
    print(header(fields), file=out)
    seen = 0
    first_frame: int | None = None
    while max_frames <= 0 or seen < max_frames:
        drained = client.drain()
        if drained.dropped:
            print(f"# lost {drained.dropped} frames: poll faster", file=out)
        for sample in drained.samples:
            if first_frame is None:
                first_frame = sample.frame
            if writer is not None:
                writer.writerow([sample.frame, *(sample.values[n] for n in names)])
            if (sample.frame - first_frame) % every == 0:
                print(format_sample(sample, fields), file=out, flush=True)
            seen += 1
            if 0 < max_frames <= seen:
                break
        sleep(POLL_S)
    return seen


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    ram_map = load_ram_map(args.ram_map)
    fields = ram_map.select(args.names)
    entries = watch_entries(fields)
    write_watch(watch_entries(ram_map.fields), args.watch_file)
    probe_watch = write_watch(entries, args.watch_file.with_suffix(".probe.txt"))

    proc = None
    if args.launch:
        cfg = LaunchConfig(
            fs_uae=args.fs_uae,
            config=args.config,
            watch_file=args.watch_file,
            shell_port=args.port,
        )
        proc = launch(cfg)
        wait_for_port(
            args.port, args.host, is_alive=lambda: proc is not None and proc.poll() is None
        )

    with LuaShell.connect(args.host, args.port) as shell:
        client = BridgeClient(shell)
        client.load_bridge(BRIDGE_LUA)
        client.load_watch(probe_watch, entries)
        if args.fire:
            client.push(FIRE, 5)
        csv_file = args.csv.open("w", newline="") if args.csv else None
        try:
            run(client, fields, args.every, args.frames, sys.stdout, csv_file)
        except KeyboardInterrupt:
            pass
        finally:
            client.release()
            if csv_file is not None:
                csv_file.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
