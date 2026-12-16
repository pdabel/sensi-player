"""Let the milestone 2 ball chaser play: run at the ball, dribble at goal, shoot.

Usage (a match in play, e.g. from start_match.py, FS-UAE still open):

    python scripts/ball_chaser.py --seconds 60 --csv runs/chaser.csv

The bot drives the joystick in port 1, so keep your hands off it. It reads
the RAM map's ball, controlled-player and goal fields about 25 times a second
and changes the stick only when its decision changes. Use --up-is-plus-y if
it runs away from the ball vertically. Ctrl-C stops it and lets go of the stick.
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TextIO

from sensi_player.bots.ball_chaser import BallChaser, ChaserConfig
from sensi_player.bridge.client import BridgeClient, Sample
from sensi_player.bridge.joystick import Joystick
from sensi_player.bridge.launcher import REPO_ROOT
from sensi_player.bridge.lua_shell import DEFAULT_HOST, DEFAULT_PORT, LuaShell
from sensi_player.bridge.watch import WatchEntry, write_watch
from sensi_player.game.ram_map import RamMap, load_ram_map
from sensi_player.game.state import GameState, build_state

BRIDGE_LUA = REPO_ROOT / "emulator" / "sensi_bridge.lua"
POLL_S = 0.04  # 25 Hz; the game runs at 50 Hz PAL
NEEDED_PREFIXES = (
    "ball.",
    "goal_top.",
    "goal_bottom.",
    "match.",
    "score.",
    "team_a.",
    "team_b.",
    "player00.",
    "player11.",
)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--ram-map", type=Path, default=REPO_ROOT / "configs" / "ram_map.yaml")
    p.add_argument("--seconds", type=float, default=60.0)
    p.add_argument("--csv", type=Path, help="log state and stick each decision")
    p.add_argument("--side", choices=("a", "b", "auto"), default="auto", help="our team block")
    p.add_argument("--up-is-plus-y", action="store_true", help="if pushing up increases y")
    p.add_argument("--shoot-range", type=float, default=ChaserConfig.shoot_range)
    p.add_argument("--shoot-frames", type=int, default=ChaserConfig.shoot_frames)
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    return p.parse_args(argv)


def watch_entries(ram_map: RamMap) -> list[WatchEntry]:
    return [
        WatchEntry(f.name, f.addr, f.type, f.ptr)
        for f in ram_map.fields
        if f.name.startswith(NEEDED_PREFIXES) and ".w" not in f.name
    ]


def human_side(sample: Sample) -> str:
    """The team our joystick (port 1) drives.

    The flag looks like a controller number: 1 for port 1, 2 for the second
    joystick, 0 for the computer. With two human teams, port 1 is ours.
    """
    a, b = sample.values["team_a.human_flag"], sample.values["team_b.human_flag"]
    if a == 1 and b != 1:
        return "a"
    if b == 1 and a != 1:
        return "b"
    if bool(a) == bool(b):
        raise RuntimeError(f"cannot tell our team: human flags a={a} b={b}")
    return "a" if a else "b"


def stick_text(stick: Joystick) -> str:
    names = [n for n in ("up", "down", "left", "right", "fire") if getattr(stick, n)]
    return "+".join(names) or "-"


def play(
    client: BridgeClient,
    bot: BallChaser,
    side: str,
    ram_map: RamMap,
    seconds: float,
    log: TextIO | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Run the bot until ``seconds`` pass; returns how many decisions it made.

    With ``side`` "auto" the team is looked up on every frame, because the
    team blocks swap human flags at half time.
    """
    if ram_map.player_base is None:
        raise ValueError("RAM map has no player table base")
    writer = csv.writer(log) if log is not None else None
    if writer is not None:
        writer.writerow(
            [
                "frame",
                "phase",
                "ball_x",
                "ball_y",
                "me_x",
                "me_y",
                "has",
                "stick",
                "score_us",
                "score_them",
                "side",
            ]
        )
    end = clock() + seconds
    last: Joystick | None = None
    decisions = 0
    last_frame = -1
    auto = False
    while clock() < end:
        sample = client.snapshot()
        if sample is None or sample.frame == last_frame:
            sleep(POLL_S)
            continue
        last_frame = sample.frame
        if side == "auto" or auto:
            auto = True
            try:
                side = human_side(sample)
            except RuntimeError:
                if side == "auto":
                    sleep(POLL_S)
                    continue
        state: GameState = build_state(
            sample.frame, sample.values, side, ram_map.player_base, ram_map.player_record_size
        )
        stick = bot.decide(state)
        decisions += 1
        if stick != last:
            client.set_joystick(stick)
            last = stick
        if writer is not None:
            me = state.me
            writer.writerow(
                [
                    state.frame,
                    state.phase,
                    round(state.ball.x, 1),
                    round(state.ball.y, 1),
                    "" if me is None else round(me.x, 1),
                    "" if me is None else round(me.y, 1),
                    int(bot.has_ball(state)),
                    stick_text(stick),
                    state.score_us,
                    state.score_them,
                    side,
                ]
            )
        sleep(POLL_S)
    return decisions


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    ram_map = load_ram_map(args.ram_map)
    entries = watch_entries(ram_map)
    watch = write_watch(entries, REPO_ROOT / "runs" / "chaser_watch.txt")
    bot = BallChaser(
        ChaserConfig(
            down_is_plus_y=not args.up_is_plus_y,
            shoot_range=args.shoot_range,
            shoot_frames=args.shoot_frames,
        )
    )
    with LuaShell.connect(args.host, args.port) as shell:
        client = BridgeClient(shell)
        client.load_bridge(BRIDGE_LUA)
        client.load_watch(watch, entries)
        sample = None
        while sample is None:
            sample = client.snapshot()
            time.sleep(POLL_S)
        side = args.side
        first = human_side(sample) if side == "auto" else side
        print(f"Playing as team {first.upper()} for {args.seconds:.0f} s.")
        log = args.csv.open("w", newline="") if args.csv else None
        try:
            n = play(client, bot, side, ram_map, args.seconds, log)
            print(f"Done: {n} decisions.")
        except KeyboardInterrupt:
            pass
        finally:
            client.release()
            if log is not None:
                log.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
