"""Find the match clock: dump RAM every couple of seconds through a match, then rank counters.

Start a match first (``start_match.py`` leaves FS-UAE running), then:

    python scripts/find_clock.py                  # record a whole match, then analyse
    python scripts/find_clock.py --analyse 20261219-190000   # analyse an earlier run

Nobody needs to touch the game: the script presses fire whenever the match
has waited at a kick-off for a few seconds, so the idle team cannot stall
the second half. It stops after ``--minutes`` real minutes (default 8, enough
for two 3-minute halves, half time and stoppages) or on Ctrl-C, and the
analysis still runs on what was recorded.

Results go to runs/clock/<session>/: ``counters.csv`` (every address that only
moved one way, ranked by how close its rate is to a 0..90 minute clock),
``series.csv`` (the best candidates' values in every dump, with frame and
phase) and the dumps themselves, about 1 MB each. Dumps hold the game's code:
never commit them.
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from sensi_player.bridge.client import BridgeClient
from sensi_player.bridge.joystick import FIRE
from sensi_player.bridge.launcher import REPO_ROOT
from sensi_player.bridge.lua_shell import DEFAULT_HOST, DEFAULT_PORT, LuaShell
from sensi_player.bridge.watch import WatchEntry, write_watch
from sensi_player.game.clock_search import (
    CounterScan,
    expected_minute_rate,
    rank,
    series,
    write_counters,
)
from sensi_player.game.ram_map import MemoryRegion, RamField, load_ram_map
from sensi_player.game.ram_search import Snapshot, snapshot_path

BRIDGE_LUA = REPO_ROOT / "emulator" / "sensi_bridge.lua"
PHASE_FIELD = "match.phase"
LINEUP_PHASE = 102  # waiting for a kick-off or a keeper's kick (docs/ram_notes.md)
NUDGE_AFTER_FRAMES = 200  # 4 s at a kick-off before we press fire for the idle team
KICK_FRAMES = 5
POLL_S = 0.1
TOP_SERIES = 40
INDEX_FILE = "index.csv"


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--analyse", metavar="SESSION", help="skip recording; analyse this session")
    p.add_argument("--session", default=datetime.now().strftime("%Y%m%d-%H%M%S"))
    p.add_argument("--minutes", type=float, default=8.0, help="real minutes to record")
    p.add_argument("--every", type=int, default=100, help="frames between dumps (50 Hz)")
    p.add_argument(
        "--half-seconds", type=float, default=180.0, help="real length of a half, from the menus"
    )
    p.add_argument("--no-nudge", action="store_true", help="never press fire")
    p.add_argument("--region", action="append", help="only these regions (chip, slow)")
    p.add_argument("--ram-map", type=Path, default=REPO_ROOT / "configs" / "ram_map.yaml")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    return p.parse_args(argv)


def pick_regions(
    all_regions: Sequence[MemoryRegion], names: list[str] | None
) -> list[MemoryRegion]:
    if not names:
        return list(all_regions)
    by_name = {r.name: r for r in all_regions}
    missing = [n for n in names if n not in by_name]
    if missing:
        raise SystemExit(f"unknown region(s) {missing}; the RAM map has {sorted(by_name)}")
    return [by_name[n] for n in names]


def record(
    client: BridgeClient,
    folder: Path,
    regions: Sequence[MemoryRegion],
    total_frames: int,
    every: int,
    nudge: bool,
) -> int:
    """Dump RAM every ``every`` frames for ``total_frames``; returns the number of dumps."""
    sample = client.snapshot()
    while sample is None:
        time.sleep(POLL_S)
        sample = client.snapshot()
    start = sample.frame
    next_dump = start
    waiting_since: int | None = None
    count = 0
    with (folder / INDEX_FILE).open("w", newline="") as f:
        index = csv.writer(f)
        index.writerow(["label", "frame", "phase"])
        while sample.frame - start < total_frames:
            phase = sample.values[PHASE_FIELD]
            if sample.frame >= next_dump:
                label = f"f{sample.frame:07d}"
                for r in regions:
                    client.dump(snapshot_path(folder, label, r), r.start, r.size)
                index.writerow([label, sample.frame, phase])
                f.flush()
                count += 1
                next_dump = sample.frame + every
                print(f"dump {count} at frame {sample.frame}, phase {phase}", flush=True)
            if phase == LINEUP_PHASE:
                waiting_since = sample.frame if waiting_since is None else waiting_since
                if nudge and sample.frame - waiting_since >= NUDGE_AFTER_FRAMES:
                    client.push(FIRE, KICK_FRAMES)
                    waiting_since = sample.frame
            else:
                waiting_since = None
            time.sleep(POLL_S)
            sample = client.snapshot() or sample
    return count


def read_index(folder: Path) -> list[tuple[str, int, int]]:
    with (folder / INDEX_FILE).open(newline="") as f:
        return [(row["label"], int(row["frame"]), int(row["phase"])) for row in csv.DictReader(f)]


def analyse(folder: Path, regions: Sequence[MemoryRegion], half_seconds: float) -> None:
    index = [row for row in read_index(folder) if _complete(folder, row[0], regions)]
    if len(index) < 3:
        raise SystemExit(f"only {len(index)} complete dumps in {folder}; need at least 3")
    target = expected_minute_rate(half_seconds)
    # A 0..90 clock over the run moves on at most one dump in two at the
    # default spacing; ask for an eighth of the dumps to allow for pauses.
    min_steps = max(2, len(index) // 8)
    found = []
    for width in (2, 1):
        scan = CounterScan(regions, width)
        for label, frame, _ in index:
            scan.add(frame, Snapshot.load(folder, label, regions))
        found.extend(scan.counters(min_steps))
    ranked = rank(found, target)
    with (folder / "counters.csv").open("w", newline="") as f:
        write_counters(f, ranked, target)
    top = [(c.addr, c.width) for c in ranked[:TOP_SERIES]]
    rows = series((Snapshot.load(folder, label, regions) for label, _, _ in index), regions, top)
    with (folder / "series.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["label", "frame", "phase"] + [f"{a:#08x}/{w}" for a, w in top])
        for (label, frame, phase), values in zip(index, rows, strict=True):
            writer.writerow([label, frame, phase, *values])
    print(f"{len(index)} dumps, {len(ranked)} one-way counters; expecting {target:.2f}/1000 frames")
    print("addr      w dir steps rev  first   last  rate  x expected")
    for c in ranked[:20]:
        print(
            f"{c.addr:#08x} {c.width} {c.direction:+d} {c.steps:5d} {c.reversals:3d}"
            f" {c.first:6d} {c.last:6d} {c.rate:6.2f} {c.rate / target:5.2f}"
        )
    print(f"wrote {folder / 'counters.csv'} and {folder / 'series.csv'}")


def _complete(folder: Path, label: str, regions: Sequence[MemoryRegion]) -> bool:
    """False for a dump cut short when the run was stopped mid-write."""
    return all(
        snapshot_path(folder, label, r).exists()
        and snapshot_path(folder, label, r).stat().st_size == r.size
        for r in regions
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    ram_map = load_ram_map(args.ram_map)
    regions = pick_regions(ram_map.regions, args.region)
    session = args.analyse or args.session
    folder = REPO_ROOT / "runs" / "clock" / session
    if not args.analyse:
        folder.mkdir(parents=True, exist_ok=True)
        phase: RamField = ram_map.get(PHASE_FIELD)
        entries = [WatchEntry(phase.name, phase.addr, phase.type, phase.ptr)]
        watch = write_watch(entries, folder / "watch.txt")
        with LuaShell.connect(args.host, args.port) as shell:
            client = BridgeClient(shell)
            client.load_bridge(BRIDGE_LUA)
            client.load_watch(watch, entries)
            frames = int(args.minutes * 60 * 50)
            print(f"recording to {folder} for {args.minutes} min; Ctrl-C stops early")
            try:
                record(client, folder, regions, frames, args.every, not args.no_nudge)
            except KeyboardInterrupt:
                print("stopped; analysing what was recorded")
            finally:
                client.release()
    analyse(folder, regions, args.half_seconds)
    return 0


if __name__ == "__main__":
    sys.exit(main())
