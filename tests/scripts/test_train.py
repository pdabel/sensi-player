"""The training command as Paul uses it: start, Ctrl-C, start again, watch."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from sensi_player.train.learner import Learner

SCRIPTS = Path(__file__).parents[2] / "scripts"


@pytest.fixture
def modules(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], object]:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    return __import__


def start(run: Path) -> subprocess.Popen[str]:
    code = (
        "import sys, pathlib; sys.path.insert(0, sys.argv[1]); import train;"
        "train.RUNS = pathlib.Path(sys.argv[2]);"
        "sys.exit(train.main(['--toy', '--copies', '2', '--report-every', '0.1']))"
    )
    return subprocess.Popen(
        [sys.executable, "-c", code, str(SCRIPTS), str(run)],
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )


def ctrl_c_after(proc: subprocess.Popen[str], text: str) -> str:
    """Press it as a terminal does: every process in the group gets the signal."""
    assert proc.stdout is not None
    seen = ""
    for line in proc.stdout:
        seen += line
        if text in line:
            os.killpg(proc.pid, signal.SIGINT)
            break
    seen += proc.communicate(timeout=30)[0]
    assert proc.returncode == 0, seen
    return seen


def test_ctrl_c_saves_and_the_same_command_carries_on(tmp_path: Path) -> None:
    first = ctrl_c_after(start(tmp_path), "Training.")
    assert "New run lesson1" in first and "Saved at" in first
    second = ctrl_c_after(start(tmp_path), "Training.")
    assert "Carrying on with run lesson1" in second
    assert Learner.load(tmp_path / "lesson1" / "latest.npz").lesson == "empty-goal"


def test_watching(
    modules: Callable[[str], object], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    training, watch = modules("train"), modules("watch_bot")
    training.RUNS = tmp_path  # type: ignore[attr-defined]
    with pytest.raises(SystemExit, match="Nothing saved"):
        watch.main(["--toy"])  # type: ignore[attr-defined]
    learner = Learner.new("empty-goal")
    learner.save(tmp_path / "lesson1" / "latest.npz")
    learner.save(tmp_path / "lesson1" / "snapshots" / "0003.npz")
    assert watch.main(["--toy", "--tries", "1", "--save", "3"]) == 0  # type: ignore[attr-defined]
    assert "of 1 tries" in capsys.readouterr().out
    learner.save(tmp_path / "downloads" / "bot.npz")
    downloaded = str(tmp_path / "downloads" / "bot.npz")
    assert watch.main(["--toy", "--tries", "1", "--save", downloaded]) == 0  # type: ignore[attr-defined]
    with pytest.raises(SystemExit, match="No snapshot 4"):
        watch.main(["--toy", "--save", "4"])  # type: ignore[attr-defined]


def test_one_window_at_a_time(modules: Callable[[str], object], tmp_path: Path) -> None:
    training = modules("train")
    held = training.lock(tmp_path / "x")  # type: ignore[attr-defined]
    with pytest.raises(SystemExit, match="already training"):
        training.lock(tmp_path / "x")  # type: ignore[attr-defined]
    del held
