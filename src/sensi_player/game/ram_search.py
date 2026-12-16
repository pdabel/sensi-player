"""Find unknown RAM addresses by narrowing a candidate list across memory dumps.

This is the classic "cheat search": dump all of RAM, change one thing on screen
(score a goal, run right), dump again, and keep only the addresses whose values
changed the way the screen did. The static disassembly cannot help with the
match engine, which the game loads into slow RAM at run time, so camera, clock
and player positions have to be found this way.

Dumps are raw big-endian bytes, one file per region, as ``sensi.dump`` in
``emulator/sensi_bridge.lua`` writes them. The search itself never touches the
emulator, so tests run on synthetic dumps.
"""

from __future__ import annotations

import csv
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

import numpy as np
import numpy.typing as npt

from sensi_player.game.ram_map import MemoryRegion

IntArray = npt.NDArray[np.int64]

# Ops that compare the newest dump with the one before it.
RELATIVE_OPS = frozenset({"changed", "same", "inc", "dec", "delta"})
# Ops that test the newest dump against a value given by the user.
VALUE_OPS = frozenset({"eq", "ne", "lt", "gt", "delta"})


@dataclass(frozen=True)
class Snapshot:
    """All dumped regions at one moment, labelled by what was on screen."""

    label: str
    data: dict[str, bytes]

    @classmethod
    def load(cls, folder: Path, label: str, regions: Sequence[MemoryRegion]) -> Snapshot:
        data = {}
        for r in regions:
            raw = snapshot_path(folder, label, r).read_bytes()
            if len(raw) != r.size:
                raise ValueError(f"{label}.{r.name}: {len(raw)} bytes, expected {r.size}")
            data[r.name] = raw
        return cls(label=label, data=data)


def snapshot_path(folder: Path, label: str, region: MemoryRegion) -> Path:
    return folder / f"{label}.{region.name}.bin"


def _dtype(width: int, signed: bool) -> np.dtype[np.integer]:
    kind = "i" if signed else "u"
    return np.dtype(f">{kind}{width}")


class RamSearch:
    """Candidate addresses of one width (1 or 2 bytes), narrowed step by step.

    Words are only tried at even addresses, as the 68000 requires.
    """

    def __init__(self, regions: Sequence[MemoryRegion], width: int = 2, signed: bool = False):
        if width not in (1, 2):
            raise ValueError("width must be 1 or 2 bytes")
        if not regions:
            raise ValueError("need at least one memory region")
        self.regions = tuple(regions)
        self.width = width
        self.signed = signed
        self.history: list[Snapshot] = []
        self._candidates: dict[str, IntArray] = {}
        self._undo: list[dict[str, IntArray]] = []

    def add(self, snap: Snapshot) -> int:
        """Record a dump; the first one makes every address a candidate."""
        for r in self.regions:
            if len(snap.data.get(r.name, b"")) != r.size:
                raise ValueError(f"snapshot {snap.label!r} lacks a full {r.name} region")
        if not self.history:
            self._candidates = {
                r.name: np.arange(0, r.size - self.width + 1, self.width, dtype=np.int64)
                for r in self.regions
            }
        self.history.append(snap)
        return self.count()

    def reset(self) -> int:
        """Start again from every address, keeping the dumps."""
        self._undo.append(self._candidates)
        self._candidates = {
            r.name: np.arange(0, r.size - self.width + 1, self.width, dtype=np.int64)
            for r in self.regions
        }
        return self.count()

    def count(self) -> int:
        return sum(len(v) for v in self._candidates.values())

    def filter(self, op: str, value: int | None = None) -> int:
        """Keep candidates where the newest dump satisfies ``op``; returns how many remain.

        ``eq/ne/lt/gt N`` test the newest value; ``changed/same/inc/dec`` compare
        it with the dump before; ``delta N`` keeps new - old == N.
        """
        if op not in RELATIVE_OPS | VALUE_OPS:
            raise ValueError(f"unknown op {op!r}")
        if op in VALUE_OPS and value is None:
            raise ValueError(f"{op} needs a value")
        if not self.history:
            raise ValueError("take a dump first")
        if op in RELATIVE_OPS and len(self.history) < 2:
            raise ValueError(f"{op} compares two dumps; take another first")
        test = _test(op, value)
        kept: dict[str, IntArray] = {}
        for r in self.regions:
            offsets = self._candidates[r.name]
            new = self._values(self.history[-1], r, offsets)
            old = self._values(self.history[-2], r, offsets) if len(self.history) > 1 else new
            kept[r.name] = offsets[test(new, old)]
        self._undo.append(self._candidates)
        self._candidates = kept
        return self.count()

    def undo(self) -> int:
        if not self._undo:
            raise ValueError("nothing to undo")
        self._candidates = self._undo.pop()
        return self.count()

    def addresses(self, limit: int | None = None) -> list[int]:
        """Candidate Amiga addresses in ascending order."""
        out: list[int] = []
        for r in sorted(self.regions, key=lambda r: r.start):
            out.extend(int(r.start + o) for o in self._candidates[r.name])
            if limit is not None and len(out) >= limit:
                return out[:limit]
        return out

    def values(self, addr: int) -> list[int]:
        """The value at ``addr`` in every dump so far, oldest first."""
        r = self._region_of(addr)
        offset = np.array([addr - r.start], dtype=np.int64)
        return [int(self._values(s, r, offset)[0]) for s in self.history]

    def word_values(self, addr: int) -> list[int]:
        """The 16-bit word at an even ``addr`` in every dump, whatever this search's width."""
        if addr % 2:
            raise ValueError(f"word at odd address {addr:#x}")
        r = self._region_of(addr)
        dtype = _dtype(2, self.signed)
        return [
            int(np.frombuffer(s.data[r.name], dtype=np.uint8).view(dtype)[(addr - r.start) // 2])
            for s in self.history
        ]

    def write_csv(self, out: TextIO, limit: int | None = None) -> int:
        """Candidates with their value in each dump, for sharing or a later look."""
        writer = csv.writer(out)
        writer.writerow(["addr", *(s.label for s in self.history)])
        addrs = self.addresses(limit)
        for a in addrs:
            writer.writerow([f"{a:#08x}", *self.values(a)])
        return len(addrs)

    def _region_of(self, addr: int) -> MemoryRegion:
        for r in self.regions:
            if r.contains(addr):
                return r
        raise ValueError(f"{addr:#x} is in no dumped region")

    def _values(self, snap: Snapshot, r: MemoryRegion, offsets: IntArray) -> IntArray:
        raw = np.frombuffer(snap.data[r.name], dtype=np.uint8)
        if self.width == 1:
            vals = raw[offsets].astype(np.int64)
            if self.signed:
                vals = np.where(vals >= 128, vals - 256, vals)
            return vals
        words = raw.view(_dtype(2, self.signed))
        return words[offsets // 2].astype(np.int64)


def _test(op: str, value: int | None) -> Callable[[IntArray, IntArray], npt.NDArray[np.bool_]]:
    v = 0 if value is None else value
    tests: dict[str, Callable[[IntArray, IntArray], npt.NDArray[np.bool_]]] = {
        "eq": lambda new, old: new == v,
        "ne": lambda new, old: new != v,
        "lt": lambda new, old: new < v,
        "gt": lambda new, old: new > v,
        "changed": lambda new, old: new != old,
        "same": lambda new, old: new == old,
        "inc": lambda new, old: new > old,
        "dec": lambda new, old: new < old,
        "delta": lambda new, old: new - old == v,
    }
    return tests[op]
