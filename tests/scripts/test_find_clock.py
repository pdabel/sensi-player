from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from sensi_player.bridge.client import Sample
from sensi_player.bridge.joystick import FIRE, Joystick
from sensi_player.game.ram_map import MemoryRegion

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "find_clock.py"
SLOW = MemoryRegion("slow", 0xC00000, 0x10)


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("find_clock_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["find_clock_script"] = module
    spec.loader.exec_module(module)
    return module


fc = _load()


class FakeClient:
    """A match where each snapshot() is 50 frames on; word 0 counts game minutes."""

    def __init__(self, phases: list[int]) -> None:
        self.frame = 0
        self.phases = phases
        self.pushed: list[tuple[Joystick, int]] = []

    def snapshot(self) -> Sample:
        self.frame += 50
        phase = self.phases[min(self.frame // 50, len(self.phases) - 1)]
        return Sample(self.frame, {"match.phase": phase})

    def dump(self, path: Path, start: int, length: int) -> Path:
        data = bytearray(length)
        data[0:2] = (self.frame // 200).to_bytes(2, "big")
        data[2:4] = (self.frame % 65536).to_bytes(2, "big")
        path.write_bytes(bytes(data))
        return path

    def push(self, stick: Joystick, frames: int) -> int:
        self.pushed.append((stick, frames))
        return 1


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fc.time, "sleep", lambda s: None)


def test_record_then_analyse_finds_the_clock(tmp_path: Path) -> None:
    client = FakeClient([100] * 400)
    n = fc.record(client, tmp_path, [SLOW], total_frames=10_000, every=100, nudge=True)
    assert n == 100
    assert client.pushed == []
    fc.analyse(tmp_path, [SLOW], half_seconds=180)
    with (tmp_path / "counters.csv").open() as f:
        top = next(csv.DictReader(f))
    assert top["addr"] == "0xc00000"
    with (tmp_path / "series.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 100 and rows[-1]["phase"] == "100"


def test_record_presses_fire_when_a_kick_off_waits(tmp_path: Path) -> None:
    client = FakeClient([102] * 20 + [100] * 20)
    fc.record(client, tmp_path, [SLOW], total_frames=1500, every=500, nudge=True)
    assert client.pushed and client.pushed[0] == (FIRE, fc.KICK_FRAMES)


def test_analyse_skips_a_dump_cut_short(tmp_path: Path) -> None:
    client = FakeClient([100] * 400)
    fc.record(client, tmp_path, [SLOW], total_frames=2000, every=100, nudge=False)
    last = sorted(tmp_path.glob("*.slow.bin"))[-1]
    last.write_bytes(b"\0")
    fc.analyse(tmp_path, [SLOW], half_seconds=180)
    with (tmp_path / "series.csv").open() as f:
        assert len(list(csv.DictReader(f))) == 19
