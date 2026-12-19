from __future__ import annotations

import io

import pytest

from sensi_player.game.clock_search import (
    CounterScan,
    expected_minute_rate,
    rank,
    series,
    write_counters,
)
from sensi_player.game.ram_map import MemoryRegion
from sensi_player.game.ram_search import Snapshot

SLOW = MemoryRegion("slow", 0xC00000, 0x20)


def snap(label: str, words: dict[int, int]) -> Snapshot:
    data = bytearray(SLOW.size)
    for off, w in words.items():
        data[off : off + 2] = (w & 0xFFFF).to_bytes(2, "big")
    return Snapshot(label, {"slow": bytes(data)})


def half_match() -> CounterScan:
    """Dumps every 100 frames: a minute clock, a frame timer, a countdown, noise."""
    scan = CounterScan([SLOW])
    for i in range(20):
        frame = 1000 + 100 * i
        minute = (frame - 1000) * 45 // 9000  # 45 game minutes in 3 real minutes
        noise = 5 + (-1) ** i * (i % 4)
        words = {0x00: minute, 0x02: frame, 0x04: 500 - i, 0x06: noise, 0x08: 3}
        scan.add(frame, snap(f"s{i}", words))
    return scan


def test_expected_rate_for_three_minute_halves() -> None:
    assert expected_minute_rate(180) == pytest.approx(5.0)


def test_scan_finds_one_way_counters_and_their_rates() -> None:
    found = {(c.addr, c.direction): c for c in half_match().counters(min_steps=5)}
    clock = found[(0xC00000, 1)]
    assert clock.rate == pytest.approx(9 / 1900 * 1000)
    assert (clock.first, clock.last, clock.reversals) == (0, 9, 0)
    assert found[(0xC00002, 1)].rate == pytest.approx(1000)
    assert found[(0xC00004, -1)].rate == pytest.approx(19 / 1900 * 1000)
    assert 0xC00006 not in {a for a, _ in found}  # goes both ways
    assert 0xC00008 not in {a for a, _ in found}  # never moves


def test_rank_puts_the_clock_first() -> None:
    ranked = rank(half_match().counters(min_steps=5), expected_minute_rate(180))
    assert ranked[0].addr == 0xC00000
    out = io.StringIO()
    assert write_counters(out, ranked, 5.0) == len(ranked)
    assert out.getvalue().splitlines()[1].startswith("0xc00000,2,1,")


def test_reset_at_half_time_is_allowed_and_not_subtracted() -> None:
    scan = CounterScan([SLOW], width=1)
    values = [0, 10, 20, 30, 45, 0, 10, 20]
    for i, v in enumerate(values):
        scan.add(i * 100, snap(f"s{i}", {0x10: v}))
    (c,) = [c for c in scan.counters(min_steps=4) if c.addr == 0xC00011]
    assert (c.steps, c.reversals) == (6, 1)
    assert c.rate == pytest.approx(65 / 700 * 1000)


def test_frames_must_increase_and_regions_be_whole() -> None:
    scan = CounterScan([SLOW])
    scan.add(10, snap("a", {}))
    with pytest.raises(ValueError):
        scan.add(10, snap("b", {}))
    with pytest.raises(ValueError):
        scan.add(20, Snapshot("c", {"slow": b"\0"}))
    with pytest.raises(ValueError):
        scan.counters(min_steps=1)


def test_series_reads_words_and_bytes() -> None:
    snaps = [snap("a", {0x04: 0x0102}), snap("b", {0x04: 0x0304})]
    assert series(snaps, [SLOW], [(0xC00004, 2), (0xC00005, 1)]) == [[0x0102, 2], [0x0304, 4]]
    with pytest.raises(ValueError):
        series(snaps, [SLOW], [(0x10, 2)])
