"""Load ``configs/ram_map.yaml`` into flat, typed fields.

The YAML groups addresses by subject (ball, score, teams...). Everything
downstream wants one flat list of named scalar values, e.g. ``camera.x`` or
``team_a.controlled_player_ptr``, so this module flattens it once. It is the
only place in Python that knows the YAML layout.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

DEFAULT_RAM_MAP = Path(__file__).resolve().parents[3] / "configs" / "ram_map.yaml"
SCALAR_GROUPS = ("camera", "ball", "candidates", "input", "score", "match")


@dataclass(frozen=True)
class RamField:
    """One scalar value in Amiga memory (24-bit address, big-endian)."""

    name: str
    addr: int
    type: str
    verified: bool
    conflict: bool = False
    note: str = ""
    ptr: int | None = None  # set: addr is an offset from the long pointer stored here


@dataclass(frozen=True)
class MemoryRegion:
    """A block of RAM on the emulated machine, e.g. chip RAM at $000000."""

    name: str
    start: int
    size: int

    def contains(self, addr: int) -> bool:
        return self.start <= addr < self.start + self.size


@dataclass(frozen=True)
class RamMap:
    fields: tuple[RamField, ...]
    disk1_sha1: str | None
    disk2_sha1: str | None
    memory_layout: str
    regions: tuple[MemoryRegion, ...] = ()
    player_base: int | None = None  # address of player record 0
    player_record_size: int = 0

    def get(self, name: str) -> RamField:
        for f in self.fields:
            if f.name == name:
                return f
        raise KeyError(name)

    def select(self, names: list[str] | None) -> list[RamField]:
        """Fields by name in the order given; all fields when names is None."""
        if names is None:
            return list(self.fields)
        return [self.get(n) for n in names]


def _field(
    name: str, entry: dict[str, Any], verified: bool | None = None, ptr: int | None = None
) -> RamField:
    return RamField(
        ptr=ptr,
        name=name,
        addr=int(entry["addr"]),
        type=str(entry["type"]),
        verified=bool(entry.get("verified", False) if verified is None else verified),
        conflict=bool(entry.get("conflict", False)),
        note=str(entry.get("note", "")),
    )


def parse_ram_map(data: dict[str, Any]) -> RamMap:
    fields: list[RamField] = []
    for group in SCALAR_GROUPS:
        for key, entry in (data.get(group) or {}).items():
            if entry is not None:
                fields.append(_field(f"{group}.{key}", entry))

    teams = data.get("teams") or {}
    for side in ("a", "b"):
        block = teams.get(side)
        if block is None:
            continue
        for key, spec in (teams.get("fields") or {}).items():
            if spec is None:
                continue
            entry = {"addr": int(block["addr"]) + int(spec["offset"]), **spec}
            fields.append(_field(f"team_{side}.{key}", entry, bool(block.get("verified"))))
        for key, spec in (teams.get("pointed") or {}).items():
            entry = {"addr": int(spec["offset"]), "type": spec["type"]}
            ptr = int(block["addr"]) + int(spec["ptr_offset"])
            fields.append(_field(f"team_{side}.{key}", entry, bool(block.get("verified")), ptr))

    fields.extend(_player_fields(data))

    regions = tuple(
        MemoryRegion(name=str(name), start=int(spec["start"]), size=int(spec["size"]))
        for name, spec in (data.get("regions") or {}).items()
    )
    game = data.get("game") or {}
    players = data.get("players") or {}
    return RamMap(
        player_base=int(players["base"]) if players.get("base") is not None else None,
        player_record_size=int(players.get("record_size", 0)),
        regions=regions,
        fields=tuple(fields),
        disk1_sha1=game.get("disk1_sha1"),
        disk2_sha1=game.get("disk2_sha1"),
        memory_layout=str(data.get("memory_layout", "")),
    )


def _player_fields(data: dict[str, Any]) -> list[RamField]:
    """Fields from the table of player and object records.

    Gives each team's controlled player and the other ``pointed`` records
    (read through their pointers, since who they are changes), the fixed
    objects such as the ball, every player's position, and the raw probe
    windows.
    """
    players = data.get("players") or {}
    teams = data.get("teams") or {}
    specs = {k: v for k, v in (players.get("fields") or {}).items() if v is not None}
    ctrl = (teams.get("fields") or {}).get("controlled_player_ptr")
    verified = bool(players.get("verified", False))
    out: list[RamField] = []

    def record(prefix: str, base: int, keys: list[str], ptr: int | None = None) -> None:
        for key in keys:
            entry = {**specs[key], "addr": base + int(specs[key]["offset"])}
            checked = bool(specs[key].get("verified", verified))
            out.append(_field(f"{prefix}{key}", entry, checked, ptr))

    for name, addr in (players.get("objects") or {}).items():
        record(f"{name}.", int(addr), list(specs))
    for name, ptr in (players.get("pointed") or {}).items():
        record(f"{name}.", 0, list(specs), int(ptr))
    for side in ("a", "b"):
        block = teams.get(side)
        if block is not None and ctrl is not None:
            ptr = int(block["addr"]) + int(ctrl["offset"])
            record(f"team_{side}.ctrl_", 0, list(specs), ptr)
    if players.get("base") is not None:
        base, size = int(players["base"]), int(players["record_size"])
        for k in range(int(players.get("count", 0))):
            record(f"player{k:02d}.", base + k * size, list(players.get("per_player") or []))
    for name, win in (players.get("windows") or {}).items():
        win_ptr = int(win["ptr"]) if "ptr" in win else None
        start = 0 if win_ptr is not None else int(win["base"])
        for off in range(int(win["from"]), int(win["to"]) + 1, 2):
            label = f"m{-off}" if off < 0 else str(off)
            entry = {"addr": start + off, "type": "s16"}
            out.append(_field(f"{name}.w{label}", entry, False, win_ptr))
    return out


def load_ram_map(path: Path = DEFAULT_RAM_MAP) -> RamMap:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a mapping at top level")
    return parse_ram_map(data)
