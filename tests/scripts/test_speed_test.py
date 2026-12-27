from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

from sensi_player.bridge.client import Sample
from sensi_player.env.sensi_env import SensiEnv
from sensi_player.game.ram_map import load_ram_map

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


st = _load("speed_test")


def test_rate_line_turns_decisions_into_days() -> None:
    line = st.rate_line(1000.0, frames_per_step=4)
    assert "80.0x real time" in line
    assert "10M in 0.1 days" in line and "50M in 0.6 days" in line


def test_modes_differ_only_in_timing() -> None:
    args = st.parse_args(["--fs-uae", "x"])
    fast, exact = (st.launch_config(args, mode, "n") for mode in ("fast", "exact"))
    assert fast.extra_options == exact.extra_options
    assert "cycle_exact false" in fast.step_config and "cycle_exact true" in exact.step_config
    assert fast.extra_options["warp_mode"] == "1" and fast.extra_options["window_hidden"] == "1"


def test_says_how_to_make_a_missing_state(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match=r"save_state\.py"):
        st.main(["--state", str(tmp_path / "none.uss")])


def test_a_named_timing_is_a_mode() -> None:
    args = st.parse_args(["--timing", "mem=cycle_exact memory", "--modes", "mem"])
    assert st.launch_config(args, "mem", "n").step_config == "cycle_exact memory"
    with pytest.raises(SystemExit):
        st.parse_args(["--modes", "nope"])


def test_first_difference() -> None:
    assert st.first_difference([1, 2, 3], [1, 2, 4]) == 2
    assert st.first_difference([1, 2], [1, 2, 3]) is None


class Kickoff:
    """Stands at the kick-off for ever, or lets the ball run once play starts."""

    def __init__(self, row: dict[str, int], starts: bool) -> None:
        self.row, self.starts, self.frame = dict(row), starts, 0

    def step(self, stick: object, frames: int) -> Sample:
        self.frame += frames
        if self.starts:
            self.row["match.phase"] = 100
            self.row["ball.x"] += 1
        return Sample(self.frame, dict(self.row))

    def load_state(self, path: Path) -> Sample:
        return Sample(self.frame, dict(self.row))

    def is_running(self) -> bool:
        return True

    def close(self) -> None: ...


@pytest.mark.parametrize("starts", [True, False])
def test_play_check_tells_a_match_from_a_stuck_kick_off(
    match_row: Callable[..., dict[str, int]], starts: bool
) -> None:
    env = SensiEnv(lambda: Kickoff(match_row(), starts), [Path("k.uss")], load_ram_map())
    assert st.play_check(env, steps=30)["plays"] is starts
