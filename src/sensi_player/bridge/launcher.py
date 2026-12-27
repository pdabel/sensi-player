"""Start a Lua-patched FS-UAE 3.1.66 and wait until its Lua shell answers.

FS-UAE reads ``--key=value`` arguments as config options that override the
``.fs-uae`` file, and passes ``uae_*`` options on to the UAE core. The
launcher uses that to load ``emulator/default.lua`` (UAE's ``lua`` option)
and to give each instance its own shell port, so several can run at once.
"""

from __future__ import annotations

import os
import socket
import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from sensi_player.bridge.lua_shell import DEFAULT_HOST, DEFAULT_PORT

REPO_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class LaunchConfig:
    """How to start one emulator instance. Paths may be relative to ``workdir``."""

    fs_uae: Path = Path("fs-uae")
    config: Path = REPO_ROOT / "configs" / "sensi.fs-uae"
    default_lua: Path = REPO_ROOT / "emulator" / "default.lua"
    watch_file: Path | None = None
    workdir: Path = REPO_ROOT
    shell_port: int = DEFAULT_PORT
    print_every: int = 50
    record_inputs: Path | None = None
    replay_inputs: Path | None = None
    step_dir: Path | None = None  # pipes for step_bridge.lua; None unless stepping
    step_config: str = ""  # UAE options step_bridge.lua keeps set, "name value ..."
    log_file: Path | None = None  # stdout and stderr go here; None = ours
    extra_options: Mapping[str, str] = field(default_factory=dict)


def build_command(cfg: LaunchConfig) -> list[str]:
    options = {
        "lua_shell": "1",
        "lua_shell_port": str(cfg.shell_port),
        "uae_lua": str(cfg.default_lua.resolve()),
        **cfg.extra_options,
    }
    return [str(cfg.fs_uae), str(cfg.config.resolve())] + [
        f"--{key}={value}" for key, value in options.items()
    ]


def build_env(cfg: LaunchConfig, base: Mapping[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base is None else base)
    # SDL 2.32's HIDAPI joystick driver corrupts the heap under FS-UAE 3.1.66 on
    # macOS when a USB HID stick is attached (crash in hid_report_callback).
    env.setdefault("SDL_JOYSTICK_HIDAPI", "0")
    env["SENSI_PRINT_EVERY"] = str(cfg.print_every)
    if cfg.watch_file is not None:
        env["SENSI_WATCH"] = str(cfg.watch_file.resolve())
    if cfg.record_inputs is not None:
        env["SENSI_RECORD"] = str(cfg.record_inputs.resolve())
    if cfg.replay_inputs is not None:
        env["SENSI_REPLAY"] = str(cfg.replay_inputs.resolve())
    if cfg.step_dir is not None:
        env["SENSI_STEP_DIR"] = str(cfg.step_dir.resolve())
        env["SENSI_STEP_CONFIG"] = cfg.step_config
    return env


def launch(cfg: LaunchConfig) -> subprocess.Popen[bytes]:
    """Start FS-UAE; its output (default.lua prints) goes to ours or to ``log_file``."""
    if cfg.log_file is None:
        return subprocess.Popen(build_command(cfg), cwd=cfg.workdir, env=build_env(cfg))
    cfg.log_file.parent.mkdir(parents=True, exist_ok=True)
    with cfg.log_file.open("wb") as log:
        return subprocess.Popen(
            build_command(cfg),
            cwd=cfg.workdir,
            env=build_env(cfg),
            stdout=log,
            stderr=subprocess.STDOUT,
        )


def wait_for_port(
    port: int,
    host: str = DEFAULT_HOST,
    timeout_s: float = 30.0,
    poll_s: float = 0.25,
    is_alive: Callable[[], bool] = lambda: True,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Block until something listens on host:port.

    Raises TimeoutError after ``timeout_s`` seconds, or RuntimeError as soon as
    ``is_alive`` says the emulator process has exited.
    """
    deadline = clock() + timeout_s
    while True:
        if not is_alive():
            raise RuntimeError("FS-UAE exited before its Lua shell opened")
        try:
            with socket.create_connection((host, port), timeout=poll_s):
                return
        except OSError:
            pass
        if clock() >= deadline:
            raise TimeoutError(f"no Lua shell on {host}:{port} after {timeout_s} s")
        sleep(poll_s)
