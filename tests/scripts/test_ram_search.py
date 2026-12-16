from __future__ import annotations

import importlib.util
import io
import sys
from pathlib import Path
from types import ModuleType

import pytest

from sensi_player.bridge.joystick import Joystick
from sensi_player.game.ram_map import MemoryRegion
from sensi_player.game.ram_search import RamSearch

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ram_search.py"
REGIONS = (MemoryRegion("chip", 0x0, 0x10), MemoryRegion("slow", 0xC00000, 0x10))


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ram_search_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["ram_search_script"] = module
    spec.loader.exec_module(module)
    return module


rs = _load()


class FakeClient:
    """Memory the test edits between dumps; the stick queue drains on each busy()."""

    def __init__(self) -> None:
        self.mem: dict[int, int] = {}
        self.pushed: list[tuple[Joystick, int]] = []
        self.queue = 0

    def frame(self) -> int:
        return 42

    def dump(self, path: Path, start: int, length: int) -> Path:
        data = bytearray(length)
        for addr, word in self.mem.items():
            if start <= addr < start + length:
                data[addr - start : addr - start + 2] = word.to_bytes(2, "big")
        path.write_bytes(bytes(data))
        return path

    def push(self, stick: Joystick, frames: int) -> int:
        self.pushed.append((stick, frames))
        self.queue = 1
        return 1

    def busy(self) -> int:
        left, self.queue = self.queue, 0
        return left


def make_shell(tmp_path: Path) -> tuple[ModuleType, FakeClient, io.StringIO]:
    client = FakeClient()
    out = io.StringIO()
    shell = rs.SearchShell(RamSearch(REGIONS), tmp_path, client, out=out, sleep=lambda _: None)
    return shell, client, out


def test_score_search_session(tmp_path: Path) -> None:
    shell, client, out = make_shell(tmp_path)
    for line in ["snap 0-0", "eq 0"]:
        shell.onecmd(line)
    client.mem[0xC00004] = 1
    client.mem[0x000002] = 9
    for line in ["snap 1-0", "eq 1", "save score"]:
        shell.onecmd(line)
    text = out.getvalue()
    assert "dump '0-0' at frame 42: 16 candidates" in text
    assert "1 candidates" in text
    assert "0xc00004         0        1" in text
    assert (tmp_path / "score.csv").read_text().splitlines()[1] == "0xc00004,0,1"


def test_hold_pushes_and_waits(tmp_path: Path) -> None:
    shell, client, out = make_shell(tmp_path)
    shell.onecmd("hold up+right 25")
    assert client.pushed == [(Joystick(up=True, right=True), 25)]
    assert "held up+right for 25 frames" in out.getvalue()


def test_errors_are_reported_not_raised(tmp_path: Path) -> None:
    shell, _, out = make_shell(tmp_path)
    shell.onecmd("eq 1")
    shell.onecmd("hold sideways 3")
    shell.onecmd("frobnicate")
    text = out.getvalue()
    assert "error: take a dump first" in text
    assert "unknown direction 'sideways'" in text
    assert "unknown command 'frobnicate'" in text


def test_parse_helpers() -> None:
    assert rs.parse_int("0x64") == 100
    assert rs.parse_stick("fire") == Joystick(fire=True)
    with pytest.raises(ValueError):
        rs.parse_stick("up+down")
    assert [r.name for r in rs.pick_regions(REGIONS, ["slow"])] == ["slow"]
    with pytest.raises(SystemExit):
        rs.pick_regions(REGIONS, ["fast"])


def test_peek_shows_words_in_every_dump(tmp_path: Path) -> None:
    shell, client, out = make_shell(tmp_path)
    client.mem[0xC00002] = 5
    shell.onecmd("snap a")
    client.mem[0xC00002] = 6
    shell.onecmd("snap b")
    shell.onecmd("peek 0xc00002 2")
    lines = out.getvalue().splitlines()
    assert lines[-2] == "0xc00002         5        6"
    assert lines[-1].startswith("0xc00004")
