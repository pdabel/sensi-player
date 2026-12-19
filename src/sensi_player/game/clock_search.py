"""Find counters in a series of RAM dumps taken while a match runs by itself.

The match clock cannot be found from the static disassembly (the match engine
is copied into slow RAM at run time), and searching for it by hand with
``ram_search.py`` means waiting a game minute between every filter. Instead,
dumps taken every couple of seconds over a whole match are scanned once for
values that only ever move one way, and each is given its average rate.

The match clock shows 0 to 90 game minutes over two halves whose real length
is set in the menus (3 real minutes per half by default), so it should move
in one direction at about 90 / (6 * 60 * 50) units per 50 Hz frame, give or
take stoppages and the half-time break. A per-frame timer moves at 1 unit per
frame. Ranking by distance from the expected rate puts the clock near the top
without assuming its exact start value, direction or encoding.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TextIO

import numpy as np
import numpy.typing as npt

from sensi_player.game.ram_map import MemoryRegion
from sensi_player.game.ram_search import Snapshot

IntArray = npt.NDArray[np.int64]
FRAMES_PER_SECOND = 50  # PAL
CSV_HEADER = (
    "addr", "width", "direction", "steps", "reversals", "first", "last", "low", "high",
    "rate_per_1000_frames", "ratio_to_expected",
)  # fmt: skip


def expected_minute_rate(half_seconds: float) -> float:
    """Game minutes per 1000 frames when each 45-minute half lasts ``half_seconds`` real seconds."""
    return 45.0 / (half_seconds * FRAMES_PER_SECOND) * 1000.0


@dataclass(frozen=True)
class Counter:
    """One address whose value moved mostly one way across the dumps.

    ``rate`` is the net movement in the main direction per 1000 frames (50 Hz),
    always positive; ``direction`` is +1 for counting up and -1 for down.
    """

    addr: int
    width: int
    direction: int
    steps: int  # dumps where it moved in the main direction
    reversals: int  # dumps where it moved the other way (resets, half time)
    first: int
    last: int
    low: int
    high: int
    rate: float

    def distance(self, target_rate: float) -> float:
        """How far the rate is from ``target_rate``, as a ratio on a log scale."""
        return abs(math.log(self.rate / target_rate)) if self.rate > 0 else math.inf


class CounterScan:
    """Statistics for every address, updated one dump at a time.

    Holding all dumps of a match in memory would take hundreds of megabytes,
    so only running totals are kept: one pass over the files is enough.
    """

    def __init__(self, regions: Sequence[MemoryRegion], width: int = 2) -> None:
        if width not in (1, 2):
            raise ValueError("width must be 1 or 2 bytes")
        if not regions:
            raise ValueError("need at least one memory region")
        self.regions = tuple(regions)
        self.width = width
        self.frames: list[int] = []
        self._prev: dict[str, IntArray] = {}
        self._first: dict[str, IntArray] = {}
        self._low: dict[str, IntArray] = {}
        self._high: dict[str, IntArray] = {}
        self._ups: dict[str, IntArray] = {}
        self._downs: dict[str, IntArray] = {}
        self._sum_up: dict[str, IntArray] = {}
        self._sum_down: dict[str, IntArray] = {}

    def add(self, frame: int, snap: Snapshot) -> None:
        """Add a dump taken at emulator ``frame``; frames must increase."""
        if self.frames and frame <= self.frames[-1]:
            raise ValueError(f"frame {frame} is not after {self.frames[-1]}")
        for r in self.regions:
            raw = snap.data.get(r.name, b"")
            if len(raw) != r.size:
                raise ValueError(f"snapshot {snap.label!r} lacks a full {r.name} region")
            vals = _values(raw, self.width)
            if not self.frames:
                zeros = np.zeros_like(vals)
                self._first[r.name] = vals
                self._low[r.name] = vals.copy()
                self._high[r.name] = vals.copy()
                for d in (self._ups, self._downs, self._sum_up, self._sum_down):
                    d[r.name] = zeros.copy()
            else:
                diff = vals - self._prev[r.name]
                up, down = diff > 0, diff < 0
                self._ups[r.name] += up
                self._downs[r.name] += down
                self._sum_up[r.name] += np.where(up, diff, 0)
                self._sum_down[r.name] -= np.where(down, diff, 0)
                np.minimum(self._low[r.name], vals, out=self._low[r.name])
                np.maximum(self._high[r.name], vals, out=self._high[r.name])
            self._prev[r.name] = vals
        self.frames.append(frame)

    def counters(self, min_steps: int, max_reversals: int = 2) -> list[Counter]:
        """Addresses that moved one way at least ``min_steps`` times.

        ``max_reversals`` allows for a clock that resets or jumps at half
        time or full time. Each reversal's size is left out of the rate, so a
        reset does not cancel the counting before it.
        """
        if len(self.frames) < 2:
            raise ValueError("need at least two dumps")
        elapsed = self.frames[-1] - self.frames[0]
        out: list[Counter] = []
        for r in self.regions:
            ups, downs = self._ups[r.name], self._downs[r.name]
            for direction, main, other, total in (
                (1, ups, downs, self._sum_up[r.name]),
                (-1, downs, ups, self._sum_down[r.name]),
            ):
                hits = np.nonzero((main >= min_steps) & (other <= max_reversals) & (main > other))
                for i in hits[0]:
                    out.append(
                        Counter(
                            addr=r.start + int(i) * self.width,
                            width=self.width,
                            direction=direction,
                            steps=int(main[i]),
                            reversals=int(other[i]),
                            first=int(self._first[r.name][i]),
                            last=int(self._prev[r.name][i]),
                            low=int(self._low[r.name][i]),
                            high=int(self._high[r.name][i]),
                            rate=float(total[i]) / elapsed * 1000.0,
                        )
                    )
        return out


def rank(counters: Iterable[Counter], target_rate: float) -> list[Counter]:
    """Counters closest to ``target_rate`` first."""
    return sorted(counters, key=lambda c: (c.distance(target_rate), c.reversals, c.addr))


def write_counters(out: TextIO, counters: Sequence[Counter], target_rate: float) -> int:
    writer = csv.writer(out)
    writer.writerow(CSV_HEADER)
    for c in counters:
        ratio = c.rate / target_rate
        stats = (c.width, c.direction, c.steps, c.reversals, c.first, c.last, c.low, c.high)
        writer.writerow((f"{c.addr:#08x}", *stats, f"{c.rate:.3f}", f"{ratio:.3f}"))
    return len(counters)


def series(
    snaps: Iterable[Snapshot], regions: Sequence[MemoryRegion], addrs: Sequence[tuple[int, int]]
) -> list[list[int]]:
    """Values of each ``(addr, width)`` in every dump, one row per dump.

    Used for a second, cheap pass over the best few candidates, so the CSV
    shows when each one moved (e.g. whether it froze during stoppages).
    """
    rows: list[list[int]] = []
    for snap in snaps:
        row = []
        for addr, width in addrs:
            r = next((r for r in regions if r.contains(addr)), None)
            if r is None:
                raise ValueError(f"{addr:#x} is in no dumped region")
            off = addr - r.start
            row.append(int.from_bytes(snap.data[r.name][off : off + width], "big"))
        rows.append(row)
    return rows


def _values(raw: bytes, width: int) -> IntArray:
    data = np.frombuffer(raw, dtype=np.uint8)
    if width == 1:
        return data.astype(np.int64)
    return data.view(np.dtype(">u2")).astype(np.int64)
