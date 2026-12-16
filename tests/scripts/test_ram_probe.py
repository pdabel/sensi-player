from __future__ import annotations

import importlib.util
import io
import sys
from pathlib import Path
from types import ModuleType

from sensi_player.bridge.client import BridgeClient, Drained, Sample
from sensi_player.game.ram_map import RamField

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ram_probe.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ram_probe", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["ram_probe"] = module
    spec.loader.exec_module(module)
    return module


probe = _load()
FIELDS = [
    RamField("ball.x", 0x200, "s16", verified=True),
    RamField("score.a", 0x204, "u16", verified=False, conflict=True),
    RamField("carrier", 0x208, "u32", verified=False),
]


class FakeClient:
    def __init__(self, batches: list[Drained]) -> None:
        self.batches = batches

    def drain(self) -> Drained:
        return self.batches.pop(0) if self.batches else Drained([], 0)


def _sample(frame: int) -> Sample:
    return Sample(frame, {"ball.x": frame, "score.a": 0, "carrier": 0xC07700})


def test_header_marks_unverified_and_conflicting_fields() -> None:
    assert probe.header(FIELDS) == "frame ball.x score.a! carrier?"


def test_run_prints_every_nth_frame_and_logs_all_to_csv() -> None:
    client = FakeClient(
        [Drained([_sample(10), _sample(11)], 0), Drained([_sample(12), _sample(13)], 4)]
    )
    out, csv_out = io.StringIO(), io.StringIO()
    seen = probe.run(client, FIELDS, 2, 4, out, csv_out, sleep=lambda _: None)
    assert seen == 4
    assert out.getvalue().splitlines() == [
        "frame ball.x score.a! carrier?",
        "10 10 0 0xc07700",
        "# lost 4 frames: poll faster",
        "12 12 0 0xc07700",
    ]
    rows = csv_out.getvalue().splitlines()
    assert rows[0] == "frame,ball.x,score.a,carrier"
    assert len(rows) == 5


def test_watch_entries_mirror_fields() -> None:
    entries = probe.watch_entries(FIELDS)
    assert [(e.name, e.addr, e.type) for e in entries] == [
        ("ball.x", 0x200, "s16"),
        ("score.a", 0x204, "u16"),
        ("carrier", 0x208, "u32"),
    ]


def test_parse_args_defaults() -> None:
    args = probe.parse_args(["-n", "ball.x", "--every", "1"])
    assert args.names == ["ball.x"]
    assert args.port == 6800


def test_client_type_is_bridge_client() -> None:
    assert probe.BridgeClient is BridgeClient
