from __future__ import annotations

import importlib.util
import io
import sys
from pathlib import Path
from types import ModuleType

from sensi_player.bridge.client import Drained, Sample
from sensi_player.game.ram_map import MemoryRegion, load_ram_map

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "restart_log.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("restart_log", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["restart_log"] = module
    spec.loader.exec_module(module)
    return module


rl = _load()


def _sample(frame: int, phase: int, x: int, y: int, code: int = 1) -> Sample:
    return Sample(
        frame,
        {
            "match.phase": phase,
            "match.restart_code": code,
            "match.team_in_possession_ptr": 0xA0,
            "match.ball_carrier_ptr": 0xC1BEE2,
            "match.clock_tens": 0,
            "match.clock_units": 7,
            "ball.x": x,
            "ball.y": y,
            "carrier.number": 1,
            "team_a.human_flag": 0,
            "team_b.human_flag": 1,
            "team_a.opposing_team_ptr": 0xB0,
            "team_b.opposing_team_ptr": 0xA0,
        },
    )


class FakeClient:
    def __init__(self, batches: list[Drained]) -> None:
        self.batches = batches

    def drain(self) -> Drained:
        return self.batches.pop(0)


def test_watch_list_names_exist_in_the_repo_ram_map() -> None:
    entries = rl.watch_entries(load_ram_map())
    assert [e.name for e in entries] == list(rl.FIELDS)


def test_run_prints_and_logs_a_goal_kick_like_chaser_idle() -> None:
    """runs/chaser_idle.csv frame 2121: out at (221, 692), goal kick from (244, 664)."""
    client = FakeClient(
        [
            Drained([_sample(1, 100, 221, 691), _sample(2, 101, 226, 696)], 0),
            Drained([_sample(3, 1, 230, 680), _sample(4, 102, 244, 664)], 2),
        ]
    )
    out, log = io.StringIO(), io.StringIO()
    n = rl.run(
        client, out, log, phases=True, keep_going=lambda: bool(client.batches), sleep=lambda s: None
    )
    assert n == 1
    text = out.getvalue()
    assert " 7'   phase 101 (frame 2)" in text
    assert "# lost 2 frames" in text
    assert (
        " 7' GOAL KICK (code 1, left) for team A (computer), taker #1 at (244, 664), "
        "play stopped at (226, 696)"
    ) in text
    rows = log.getvalue().splitlines()
    assert rows[0].split(",") == rl.CSV_COLUMNS
    assert rows[1] == "4,7,1,goal kick,a,0,1,226.0,696.0,244.0,664.0"


class FakeDumper:
    def __init__(self) -> None:
        self.paths: list[Path] = []

    def dump(self, path: Path, start: int, length: int) -> Path:
        self.paths.append(path)
        return path


def test_dump_moments() -> None:
    assert rl.dump_moment(100, 101) is None
    assert rl.dump_moment(101, 13) == "stop"
    assert rl.dump_moment(13, 13) is None
    assert rl.dump_moment(13, 102) == "ready"
    assert rl.dump_moment(102, 100) is None
    assert rl.dump_moment(None, 13) is None


def test_run_dumps_ram_as_play_stops_and_when_ready(tmp_path: Path) -> None:
    client = FakeClient(
        [
            Drained([_sample(1, 100, 1, 1), _sample(2, 101, 1, 1), _sample(3, 13, 1, 1, 13)], 0),
            Drained([_sample(4, 102, 2, 2, 13)], 0),
        ]
    )
    dumper = FakeDumper()
    regions = [MemoryRegion("slow", 0xC00000, 0x80000)]
    dumps = rl.StoppageDumps(dumper, tmp_path / "s", regions)
    out = io.StringIO()
    rl.run(client, out, keep_going=lambda: bool(client.batches), sleep=lambda s: None, dumps=dumps)
    dumps.close()
    assert [p.parent.name for p in dumper.paths] == ["s", "s"]
    assert "dumped RAM as f0000003_stop" in out.getvalue()
    index = (tmp_path / "s" / "index.csv").read_text().splitlines()
    assert index == [
        "label,frame,minute,phase,code,when",
        "f0000003_stop,3,7,13,13,stop",
        "f0000004_ready,4,7,102,13,ready",
    ]
