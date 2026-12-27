from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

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
