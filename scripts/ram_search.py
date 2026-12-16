"""Search all of RAM for an unknown value while the game runs ("cheat search").

Usage (FS-UAE already running with lua_shell = 1, e.g. from start_match.py):

    python scripts/ram_search.py                 # 16-bit words, unsigned
    python scripts/ram_search.py --signed        # words that can go negative
    python scripts/ram_search.py --width 1       # bytes

Then type commands at the ``search>`` prompt. A typical score search:

    snap 0-0          dump RAM, label it
    eq 0              keep addresses that read 0
    (score a goal)
    snap 1-0
    eq 1              keep addresses that went to 1
    list              show what is left, with its value in every dump

``help`` lists every command. Dumps go to runs/search/<session>/ and can be
loaded again with ``load``. They hold the game's code, so never commit them.
"""

from __future__ import annotations

import argparse
import cmd
import sys
import time
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import TextIO

from sensi_player.bridge.client import BridgeClient
from sensi_player.bridge.joystick import Joystick
from sensi_player.bridge.launcher import REPO_ROOT
from sensi_player.bridge.lua_shell import DEFAULT_HOST, DEFAULT_PORT, LuaShell
from sensi_player.game.ram_map import MemoryRegion, load_ram_map
from sensi_player.game.ram_search import RamSearch, Snapshot, snapshot_path

BRIDGE_LUA = REPO_ROOT / "emulator" / "sensi_bridge.lua"
LIST_LIMIT = 40
HOLD_DIRECTIONS = ("up", "down", "left", "right", "fire")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--ram-map", type=Path, default=REPO_ROOT / "configs" / "ram_map.yaml")
    p.add_argument("--width", type=int, choices=(1, 2), default=2, help="bytes per value")
    p.add_argument("--signed", action="store_true", help="read values as signed")
    p.add_argument("--session", default=datetime.now().strftime("%Y%m%d-%H%M%S"))
    p.add_argument("--region", action="append", help="only these regions (chip, slow)")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    return p.parse_args(argv)


def parse_stick(spec: str) -> Joystick:
    """``right``, ``up+left``, ``fire`` or ``down+fire`` as a joystick state."""
    parts = spec.lower().split("+")
    for part in parts:
        if part not in HOLD_DIRECTIONS:
            raise ValueError(f"unknown direction {part!r}; use {', '.join(HOLD_DIRECTIONS)}")
    return Joystick(**{name: name in parts for name in HOLD_DIRECTIONS})


def parse_int(text: str) -> int:
    """Decimal or 0x hex, as people copy them from the screen or the RAM map."""
    return int(text, 0)


class SearchShell(cmd.Cmd):
    """The ``search>`` prompt. Commands print results; errors never end the session."""

    prompt = "search> "

    def __init__(
        self,
        search: RamSearch,
        folder: Path,
        client: BridgeClient | None,
        out: TextIO = sys.stdout,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(stdout=out)
        self.search = search
        self.folder = folder
        self.client = client
        self.out = out
        self.sleep = sleep

    def say(self, text: str) -> None:
        print(text, file=self.out, flush=True)

    def onecmd(self, line: str) -> bool:
        try:
            return super().onecmd(line)
        except (ValueError, OSError) as exc:
            self.say(f"error: {exc}")
            return False

    def emptyline(self) -> bool:
        return False

    def default(self, line: str) -> None:
        self.say(f"unknown command {line.split()[0]!r}; type help")

    def _report(self, count: int) -> None:
        self.say(f"{count} candidates")
        if 0 < count <= 10:
            self.do_list("")

    def do_snap(self, arg: str) -> None:
        """snap [label]: dump every region now and add it to the search."""
        if self.client is None:
            raise ValueError("no emulator connected; use load")
        label = arg.strip() or f"s{len(self.search.history) + 1}"
        frame = self.client.frame()
        for r in self.search.regions:
            self.client.dump(snapshot_path(self.folder, label, r), r.start, r.size)
        count = self.search.add(Snapshot.load(self.folder, label, self.search.regions))
        self.say(f"dump {label!r} at frame {frame}: {count} candidates")

    def do_load(self, arg: str) -> None:
        """load label: add a dump saved earlier in this session folder."""
        snap = Snapshot.load(self.folder, arg.strip(), self.search.regions)
        self._report(self.search.add(snap))

    def _value_op(self, op: str, arg: str) -> None:
        self._report(self.search.filter(op, parse_int(arg.strip())))

    def do_eq(self, arg: str) -> None:
        """eq N: keep values equal to N in the newest dump (0x.. for hex)."""
        self._value_op("eq", arg)

    def do_ne(self, arg: str) -> None:
        """ne N: keep values not equal to N."""
        self._value_op("ne", arg)

    def do_lt(self, arg: str) -> None:
        """lt N: keep values below N."""
        self._value_op("lt", arg)

    def do_gt(self, arg: str) -> None:
        """gt N: keep values above N."""
        self._value_op("gt", arg)

    def do_delta(self, arg: str) -> None:
        """delta N: keep values that moved by exactly N since the dump before."""
        self._value_op("delta", arg)

    def do_changed(self, arg: str) -> None:
        """changed: keep values that differ from the dump before."""
        self._report(self.search.filter("changed"))

    def do_same(self, arg: str) -> None:
        """same: keep values equal to the dump before."""
        self._report(self.search.filter("same"))

    def do_inc(self, arg: str) -> None:
        """inc: keep values that went up since the dump before."""
        self._report(self.search.filter("inc"))

    def do_dec(self, arg: str) -> None:
        """dec: keep values that went down since the dump before."""
        self._report(self.search.filter("dec"))

    def do_undo(self, arg: str) -> None:
        """undo: take back the last filter or reset."""
        self._report(self.search.undo())

    def do_reset(self, arg: str) -> None:
        """reset: make every address a candidate again (dumps are kept)."""
        self._report(self.search.reset())

    def do_count(self, arg: str) -> None:
        """count: how many candidates are left."""
        self.say(f"{self.search.count()} candidates")

    def do_list(self, arg: str) -> None:
        """list [N]: candidates with their value in each dump (default 40)."""
        limit = parse_int(arg) if arg.strip() else LIST_LIMIT
        labels = [s.label for s in self.search.history]
        self.say("addr      " + " ".join(f"{label:>8}" for label in labels))
        for addr in self.search.addresses(limit):
            vals = " ".join(f"{v:>8}" for v in self.search.values(addr))
            self.say(f"{addr:#08x}  {vals}")
        if self.search.count() > limit:
            self.say(f"... {self.search.count() - limit} more")

    def do_peek(self, arg: str) -> None:
        """peek ADDR [WORDS]: words from ADDR on in every dump, to see a struct (default 16)."""
        words = arg.split()
        if not words:
            raise ValueError("usage: peek 0xc0ef84 16")
        start = parse_int(words[0]) & ~1
        count = parse_int(words[1]) if len(words) > 1 else 16
        labels = [s.label for s in self.search.history]
        self.say("addr      " + " ".join(f"{label:>8}" for label in labels))
        for addr in range(start, start + 2 * count, 2):
            vals = " ".join(f"{v:>8}" for v in self.search.word_values(addr))
            self.say(f"{addr:#08x}  {vals}")

    def do_save(self, arg: str) -> None:
        """save [name]: write candidates and values to runs/search/<session>/<name>.csv."""
        path = self.folder / f"{arg.strip() or 'candidates'}.csv"
        with path.open("w", newline="") as f:
            n = self.search.write_csv(f)
        self.say(f"wrote {n} candidates to {path}")

    def do_hold(self, arg: str) -> None:
        """hold DIR FRAMES: push the stick (e.g. right, up+left, fire) for FRAMES at 50 Hz."""
        if self.client is None:
            raise ValueError("no emulator connected")
        words = arg.split()
        if len(words) != 2:
            raise ValueError("usage: hold right 50")
        stick, frames = parse_stick(words[0]), parse_int(words[1])
        self.client.push(stick, frames)
        while self.client.busy() > 0:
            self.sleep(0.05)
        self.say(f"held {words[0]} for {frames} frames")

    def do_quit(self, arg: str) -> bool:
        """quit: leave (dumps stay on disk)."""
        return True

    do_EOF = do_quit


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


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    regions = pick_regions(load_ram_map(args.ram_map).regions, args.region)
    folder = REPO_ROOT / "runs" / "search" / args.session
    folder.mkdir(parents=True, exist_ok=True)
    search = RamSearch(regions, width=args.width, signed=args.signed)
    with LuaShell.connect(args.host, args.port) as shell:
        client = BridgeClient(shell)
        client.load_bridge(BRIDGE_LUA)
        print(f"dumps go to {folder}; type help for commands")
        try:
            SearchShell(search, folder, client).cmdloop()
        except KeyboardInterrupt:
            pass
        finally:
            client.release()
    return 0


if __name__ == "__main__":
    sys.exit(main())
