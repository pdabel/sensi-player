"""PipeStepper and step_bridge.lua together, with a Lua script playing FS-UAE."""

from __future__ import annotations

import os
import shutil
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

import sensi_player.bridge.stepper as stepper_module
from sensi_player.bridge.fast_state import fast_state_path, make_fast_state
from sensi_player.bridge.joystick import NEUTRAL, Joystick
from sensi_player.bridge.launcher import LaunchConfig
from sensi_player.bridge.stepper import (
    PipeStepper,
    StepperError,
    load_order,
    step_order,
    write_order,
)
from sensi_player.bridge.watch import WatchEntry

FAKE = Path(__file__).with_name("fake_fs_uae.lua")
LUA = shutil.which("lua5.2")
needs_lua = pytest.mark.skipif(
    LUA is None or sys.platform == "win32", reason="needs lua5.2 and named pipes"
)
ENTRIES = [
    WatchEntry("counter", 0xC00000, "u16"),
    WatchEntry("stick", 0xC00002, "u16"),
    WatchEntry("restored", 0xC00004, "u16"),
    WatchEntry("fast", 0xC00006, "u16"),
]
MARKER = 0xC00010


@pytest.fixture
def config(tmp_path: Path) -> LaunchConfig:
    fake = tmp_path / "fs-uae"
    fake.write_text(f'#!/bin/sh\nexec "{LUA}" "{FAKE}" "$@"\n')
    fake.chmod(0o755)
    return LaunchConfig(fs_uae=fake, log_file=tmp_path / "log.txt", step_config="cycle_exact false")


@pytest.fixture
def stepper(config: LaunchConfig) -> Iterator[PipeStepper]:
    s = PipeStepper(config, ENTRIES, MARKER)
    yield s
    s.close()


@pytest.fixture
def state(tmp_path: Path) -> Path:
    path = tmp_path / "k.uss"
    path.write_bytes(b"x")
    return path


def test_order_lines() -> None:
    assert step_order(Joystick(up=True, fire=True), 4) == "S 1 0 0 0 1 4"
    assert load_order(Path("/s/k.uss"), 0xC0EFCC) == "L 0xc0efcc /s/k.uss"
    assert write_order({0xC00000: 5, 0xC00002: -20}) == "P 12582912 5 12582914 65516"
    with pytest.raises(ValueError):
        step_order(NEUTRAL, 0)


@needs_lua
def test_runs_exactly_n_frames_and_then_waits(stepper: PipeStepper) -> None:
    a = stepper.step(NEUTRAL, 1)
    time.sleep(0.05)  # the fake runs thousands of frames in this time if not held
    b = stepper.step(NEUTRAL, 4)
    assert b.frame - a.frame == 4
    assert b.values["counter"] - a.values["counter"] == 4


@needs_lua
def test_stick_is_held_until_the_next_step(stepper: PipeStepper) -> None:
    assert stepper.step(Joystick(up=True, fire=True), 2).values["stick"] == 17
    assert stepper.step(Joystick(right=True), 1).values["stick"] == 8
    assert stepper.step(NEUTRAL, 1).values["stick"] == 0


@needs_lua
def test_load_state_answers_with_the_restored_game(stepper: PipeStepper, state: Path) -> None:
    stepper.step(Joystick(left=True), 3)
    state.write_text("fast")
    sample = stepper.load_state(state)
    assert sample.values["restored"] == 7 and sample.values["counter"] == 1000
    assert sample.values["stick"] == 0
    assert stepper.step(NEUTRAL, 4).values["counter"] == 1004


@needs_lua
def test_options_are_set_at_the_start_and_after_a_restore(
    stepper: PipeStepper, state: Path
) -> None:
    assert stepper.step(NEUTRAL, 1).values["fast"] == 1
    stepper.load_state(state)
    assert stepper.step(NEUTRAL, 1).values["fast"] == 1


@needs_lua
def test_errors_come_back_and_do_not_wedge_it(
    config: LaunchConfig, state: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("FAKE_NO_RESTORE", "1")
    stepper = PipeStepper(config, ENTRIES, MARKER)
    try:
        with pytest.raises(FileNotFoundError):
            stepper.load_state(tmp_path / "missing.uss")
        with pytest.raises(StepperError, match="never restored"):
            stepper.load_state(state)
        stepper.step(NEUTRAL, 1)
    finally:
        stepper.close()


@needs_lua
def test_close_stops_the_emulator_and_removes_the_pipes(stepper: PipeStepper) -> None:
    proc, folder = stepper._proc, stepper._dir
    assert proc is not None and folder.exists()
    stepper.close()
    assert proc.poll() is not None and not folder.exists()
    with pytest.raises(StepperError, match="closed"):
        stepper.step(NEUTRAL, 1)


@needs_lua
def test_emulator_exits_when_python_goes_away(stepper: PipeStepper) -> None:
    proc = stepper._proc
    assert proc is not None
    os.close(stepper._orders)
    stepper._orders = -1
    assert proc.wait(timeout=5) == 0


def test_reports_an_emulator_that_dies_at_boot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stepper_module, "BOOT_TIMEOUT_S", 5.0)
    dead = tmp_path / "fs-uae"
    dead.write_text("#!/bin/sh\nexit 3\n")
    dead.chmod(0o755)
    with pytest.raises(StepperError, match="code 3"):
        PipeStepper(LaunchConfig(fs_uae=dead), ENTRIES, MARKER)


@needs_lua
def test_sees_a_frozen_game(stepper: PipeStepper, state: Path) -> None:
    assert stepper.is_running()
    stepper.load_state(state)  # saved in exact timing, switched to fast at once
    assert not stepper.is_running()


@needs_lua
def test_fast_copy_of_an_exact_state_runs(config: LaunchConfig, state: Path) -> None:
    out = make_fast_state(config, state, ENTRIES, MARKER)
    assert out == fast_state_path(state) == state.with_name("k_fast.uss")
    stepper = PipeStepper(config, ENTRIES, MARKER)
    try:
        stepper.load_state(out)
        assert stepper.is_running()
    finally:
        stepper.close()


@needs_lua
def test_writes_words_between_frames(stepper: PipeStepper) -> None:
    stepper.write_words({0xC00000: 500, 0xC00004: 9})
    stepper.write_words({})
    sample = stepper.step(NEUTRAL, 1)
    assert (sample.values["counter"], sample.values["restored"]) == (501, 9)
    with pytest.raises(StepperError, match="cannot poke"):
        stepper.write_words({0xDFF000: 1})
    stepper.step(NEUTRAL, 1)
