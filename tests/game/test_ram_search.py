from __future__ import annotations

import io
from pathlib import Path

import pytest

from sensi_player.game.ram_map import MemoryRegion
from sensi_player.game.ram_search import RamSearch, Snapshot, snapshot_path

CHIP = MemoryRegion("chip", 0x0, 0x20)
SLOW = MemoryRegion("slow", 0xC00000, 0x20)
REGIONS = (CHIP, SLOW)


def snap(label: str, chip: dict[int, int], slow: dict[int, int]) -> Snapshot:
    """Two regions of words; keys are byte offsets, values 16-bit words."""

    def build(words: dict[int, int], size: int) -> bytes:
        data = bytearray(size)
        for off, w in words.items():
            data[off : off + 2] = (w & 0xFFFF).to_bytes(2, "big")
        return bytes(data)

    return Snapshot(label, {"chip": build(chip, CHIP.size), "slow": build(slow, SLOW.size)})


def test_score_style_search_narrows_to_one_address() -> None:
    s = RamSearch(REGIONS)
    assert s.add(snap("0-0", {4: 0}, {0x10: 0, 0x12: 0})) == 32
    s.filter("eq", 0)
    s.add(snap("1-0", {4: 7}, {0x10: 1, 0x12: 0}))
    assert s.filter("eq", 1) == 1
    assert s.addresses() == [0xC00010]
    assert s.values(0xC00010) == [0, 1]


def test_relative_ops_and_undo() -> None:
    s = RamSearch(REGIONS)
    s.add(snap("a", {0: 10, 2: 10, 4: 10}, {}))
    s.add(snap("b", {0: 12, 2: 9, 4: 10}, {}))
    assert s.filter("inc") == 1 and s.addresses() == [0x0]
    s.undo()
    assert s.filter("dec") == 1 and s.addresses() == [0x2]
    s.undo()
    s.filter("changed")
    assert s.addresses() == [0x0, 0x2]
    s.reset()
    assert s.filter("delta", 2) == 1


def test_signed_words_compare_as_negative() -> None:
    s = RamSearch(REGIONS, signed=True)
    s.add(snap("a", {0: 1}, {}))
    s.add(snap("b", {0: 0xFFFF}, {}))
    s.filter("dec")
    assert s.addresses(limit=1) == [0x0]
    assert s.values(0) == [1, -1]


def test_byte_width_sees_odd_addresses() -> None:
    s = RamSearch(REGIONS, width=1)
    s.add(snap("a", {}, {}))
    s.add(snap("b", {}, {0x4: 0x0001}))
    assert s.filter("changed") == 1
    assert s.addresses() == [0xC00005]


def test_errors_are_clear() -> None:
    s = RamSearch(REGIONS)
    with pytest.raises(ValueError, match="dump first"):
        s.filter("eq", 0)
    s.add(snap("a", {}, {}))
    with pytest.raises(ValueError, match="two dumps"):
        s.filter("inc")
    with pytest.raises(ValueError, match="needs a value"):
        s.filter("eq")
    with pytest.raises(ValueError, match="unknown op"):
        s.filter("near", 1)
    with pytest.raises(ValueError, match="no dumped region"):
        s.values(0x500000)
    with pytest.raises(ValueError, match="width"):
        RamSearch(REGIONS, width=4)
    with pytest.raises(ValueError, match="full chip"):
        s.add(Snapshot("bad", {"chip": b"", "slow": bytes(SLOW.size)}))


def test_csv_lists_values_per_dump(tmp_path: Path) -> None:
    s = RamSearch(REGIONS)
    s.add(snap("before", {}, {0: 3}))
    s.add(snap("after", {}, {0: 4}))
    s.filter("inc")
    out = io.StringIO()
    assert s.write_csv(out) == 1
    assert out.getvalue().splitlines() == ["addr,before,after", "0xc00000,3,4"]


def test_snapshot_loads_from_files(tmp_path: Path) -> None:
    original = snap("k", {0: 0x1234}, {2: 5})
    for r in REGIONS:
        snapshot_path(tmp_path, "k", r).write_bytes(original.data[r.name])
    assert Snapshot.load(tmp_path, "k", REGIONS) == original
    snapshot_path(tmp_path, "k", SLOW).write_bytes(b"\0\0")
    with pytest.raises(ValueError, match="expected"):
        Snapshot.load(tmp_path, "k", REGIONS)


def test_word_values_ignore_search_width() -> None:
    s = RamSearch(REGIONS, width=1, signed=True)
    s.add(snap("a", {}, {0x6: 0xFFFE}))
    assert s.word_values(0xC00006) == [-2]
    with pytest.raises(ValueError, match="odd"):
        s.word_values(0xC00007)
