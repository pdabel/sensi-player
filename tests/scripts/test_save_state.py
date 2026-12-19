from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_load("start_match")
ss = _load("save_state")


class SavingClient:
    """Writes the file the way FS-UAE would, a moment after being asked."""

    def __init__(self) -> None:
        self.saved: list[Path] = []

    def save_state(self, path: Path) -> None:
        self.saved.append(path)
        path.write_bytes(b"x" * 2048)


def test_save_waits_for_the_file(tmp_path: Path) -> None:
    client = SavingClient()
    path = tmp_path / "k.uss"
    assert ss.save(client, path) == 2048
    assert client.saved == [path]


def test_note_sits_beside_the_state(tmp_path: Path) -> None:
    path = tmp_path / "k.uss"
    assert ss.write_note(path, None) is None
    note = ss.write_note(path, " Brazil v CPU Italy ")
    assert note == tmp_path / "k.txt"
    assert note.read_text() == "Brazil v CPU Italy\n"


def test_defaults_to_kickoff() -> None:
    args = ss.parse_args([])
    assert (args.name, args.attach, args.now) == ("kickoff", False, False)
