from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from sensi_player.bridge.client import Sample

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "start_match.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("start_match", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["start_match"] = module
    spec.loader.exec_module(module)
    return module


sm = _load()


class FakeClient:
    def __init__(self, phases: list[int | None]) -> None:
        self.phases = phases
        self.frame = 0

    def snapshot(self) -> Sample | None:
        self.frame += 10
        phase = self.phases.pop(0) if len(self.phases) > 1 else self.phases[0]
        return None if phase is None else Sample(self.frame, {"match.phase": phase})


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def test_waits_until_play_phase() -> None:
    clock = Clock()
    client = FakeClient([None, 0, 0, 102, 100])
    seen: list[tuple[int, int]] = []
    frame = sm.wait_for_phase(
        client, 100, 60, clock=clock, sleep=clock.sleep, on_change=lambda f, v: seen.append((f, v))
    )
    assert frame == 50
    assert seen == [(20, 0), (40, 102), (50, 100)]


def test_times_out_with_last_phase() -> None:
    clock = Clock()
    with pytest.raises(TimeoutError, match=r"\(17\)"):
        sm.wait_for_phase(FakeClient([17]), 100, 1, clock=clock, sleep=clock.sleep)


def test_notices_emulator_exit() -> None:
    with pytest.raises(RuntimeError, match="exited"):
        sm.wait_for_phase(FakeClient([0]), 100, 60, is_alive=lambda: False)
