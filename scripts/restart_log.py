"""Print every throw-in, corner, goal kick and free kick as the game sets it up.

Start a match and leave FS-UAE open, then play it yourself:

    python scripts/start_match.py --fs-uae ~/fs-uae/fs-uae --state kickoff
    python scripts/restart_log.py                    # Ctrl-C to stop

Each time a restart is ready to be taken, one line says what the RAM map
thinks it is, which team takes it, the taker's shirt number and where the
ball is. Compare it with the screen and note any line that is wrong (the
game minute helps find it again). ``--phases`` also prints every change of
match phase, which shows codes that have no name yet. Every restart also
goes to runs/restarts.csv.
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol, TextIO

from sensi_player.bridge.client import BridgeClient, Drained
from sensi_player.bridge.launcher import REPO_ROOT
from sensi_player.bridge.lua_shell import DEFAULT_HOST, DEFAULT_PORT, LuaShell
from sensi_player.bridge.watch import WatchEntry, write_watch
from sensi_player.game.clock import game_minute
from sensi_player.game.ram_map import RamMap, load_ram_map
from sensi_player.game.restarts import RestartEvent, RestartTracker

BRIDGE_LUA = REPO_ROOT / "emulator" / "sensi_bridge.lua"
POLL_S = 0.2  # the Lua side buffers every frame in between, so 101 blips are not missed
FIELDS = (
    "match.phase",
    "match.restart_code",
    "match.team_in_possession_ptr",
    "match.ball_carrier_ptr",
    "match.clock_tens",
    "match.clock_units",
    "ball.x",
    "ball.y",
    "carrier.number",
    "team_a.human_flag",
    "team_b.human_flag",
    "team_a.opposing_team_ptr",
    "team_b.opposing_team_ptr",
)
CSV_COLUMNS = [
    "frame",
    "minute",
    "code",
    "kind",
    "side",
    "human_flag",
    "taker_number",
    "out_x",
    "out_y",
    "spot_x",
    "spot_y",
]


class Drainer(Protocol):
    def drain(self) -> Drained: ...


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--ram-map", type=Path, default=REPO_ROOT / "configs" / "ram_map.yaml")
    p.add_argument("--csv", type=Path, default=REPO_ROOT / "runs" / "restarts.csv")
    p.add_argument("--phases", action="store_true", help="also print every phase change")
    p.add_argument("--seconds", type=float, help="stop after this long (default: never)")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    return p.parse_args(argv)


def watch_entries(ram_map: RamMap) -> list[WatchEntry]:
    return [WatchEntry(f.name, f.addr, f.type, f.ptr) for f in ram_map.select(list(FIELDS))]


def csv_row(e: RestartEvent) -> list[object]:
    out = e.out_at or ("", "")
    return [
        e.frame,
        "" if e.minute is None else e.minute,
        e.code,
        e.kind.value,
        e.side or "",
        "" if e.human_flag is None else e.human_flag,
        "" if e.taker_number is None else e.taker_number,
        *(round(v, 1) if isinstance(v, float) else v for v in out),
        round(e.spot[0], 1),
        round(e.spot[1], 1),
    ]


def run(
    client: Drainer,
    out: TextIO,
    csv_out: TextIO | None = None,
    phases: bool = False,
    keep_going: Callable[[], bool] = lambda: True,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Report restarts until ``keep_going`` says stop; returns how many were seen."""
    writer = csv.writer(csv_out) if csv_out is not None else None
    if writer is not None:
        writer.writerow(CSV_COLUMNS)
    tracker = RestartTracker()
    last_phase: int | None = None
    count = 0
    while keep_going():
        drained = client.drain()
        if drained.dropped:
            print(f"# lost {drained.dropped} frames; a restart may be missing", file=out)
        for sample in drained.samples:
            phase = sample.values["match.phase"]
            if phases and phase != last_phase:
                minute = game_minute(sample.values)
                stamp = "  " if minute is None else f"{minute:>2}'"
                print(f"{stamp}   phase {phase} (frame {sample.frame})", file=out)
            last_phase = phase
            event = tracker.update(sample.frame, sample.values)
            if event is None:
                continue
            count += 1
            print(event.describe(), file=out, flush=True)
            if writer is not None:
                writer.writerow(csv_row(event))
                if csv_out is not None:
                    csv_out.flush()
        sleep(POLL_S)
    return count


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    entries = watch_entries(load_ram_map(args.ram_map))
    watch = write_watch(entries, REPO_ROOT / "runs" / "restart_watch.txt")
    args.csv.parent.mkdir(parents=True, exist_ok=True)
    end = None if args.seconds is None else time.monotonic() + args.seconds
    with args.csv.open("w", newline="") as log, LuaShell.connect(args.host, args.port) as shell:
        client = BridgeClient(shell)
        client.load_bridge(BRIDGE_LUA)
        client.load_watch(watch, entries)
        print("Watching for restarts. Play on; Ctrl-C stops.")
        try:
            n = run(
                client,
                sys.stdout,
                log,
                args.phases,
                keep_going=lambda: end is None or time.monotonic() < end,
            )
            print(f"{n} restarts logged to {args.csv}")
        except KeyboardInterrupt:
            print(f"\nStopped. Restarts are in {args.csv}")
        finally:
            client.release()
    return 0


if __name__ == "__main__":
    sys.exit(main())
