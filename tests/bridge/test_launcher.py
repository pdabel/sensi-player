from __future__ import annotations

import socket
from pathlib import Path

import pytest

from sensi_player.bridge.launcher import LaunchConfig, build_command, build_env, wait_for_port


def test_command_loads_default_lua_and_sets_port(tmp_path: Path) -> None:
    cfg = LaunchConfig(
        fs_uae=Path("/opt/fs-uae"),
        config=tmp_path / "s.fs-uae",
        default_lua=tmp_path / "default.lua",
        shell_port=6801,
        extra_options={"warp_mode": "1"},
    )
    cmd = build_command(cfg)
    assert cmd[:2] == ["/opt/fs-uae", str(tmp_path / "s.fs-uae")]
    assert "--lua_shell=1" in cmd
    assert "--lua_shell_port=6801" in cmd
    assert f"--uae_lua={tmp_path / 'default.lua'}" in cmd
    assert cmd[-1] == "--warp_mode=1"


def test_env_passes_watch_file_and_print_rate(tmp_path: Path) -> None:
    cfg = LaunchConfig(watch_file=tmp_path / "w.txt", print_every=10)
    env = build_env(cfg, base={"HOME": "/h"})
    assert env == {
        "HOME": "/h",
        "SDL_JOYSTICK_HIDAPI": "0",
        "SENSI_PRINT_EVERY": "10",
        "SENSI_WATCH": str(tmp_path / "w.txt"),
    }
    assert build_env(cfg, base={"SDL_JOYSTICK_HIDAPI": "1"})["SDL_JOYSTICK_HIDAPI"] == "1"
    assert "SENSI_WATCH" not in build_env(LaunchConfig(), base={})


def test_wait_for_port_returns_when_listening() -> None:
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    try:
        wait_for_port(server.getsockname()[1], timeout_s=1)
    finally:
        server.close()


def _closed_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port: int = s.getsockname()[1]
    s.close()
    return port


def test_wait_for_port_times_out() -> None:
    now = [0.0]

    def sleep(dt: float) -> None:
        now[0] += dt

    with pytest.raises(TimeoutError):
        wait_for_port(_closed_port(), timeout_s=1, clock=lambda: now[0], sleep=sleep)


def test_wait_for_port_notices_a_dead_emulator() -> None:
    with pytest.raises(RuntimeError, match="exited"):
        wait_for_port(_closed_port(), is_alive=lambda: False)


def test_env_passes_record_and_replay_files(tmp_path: Path) -> None:
    cfg = LaunchConfig(record_inputs=tmp_path / "r.txt", replay_inputs=tmp_path / "p.txt")
    env = build_env(cfg, base={})
    assert env["SENSI_RECORD"] == str(tmp_path / "r.txt")
    assert env["SENSI_REPLAY"] == str(tmp_path / "p.txt")
    assert "SENSI_RECORD" not in build_env(LaunchConfig(), base={})
