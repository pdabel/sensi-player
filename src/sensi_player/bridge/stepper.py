"""Lockstep control: the emulator runs N frames, answers, and waits.

``BridgeClient`` talks to a game that keeps running, which suits bots that
play in real time. Training needs the opposite: the game must stand still
while the policy decides, or the result would depend on how fast the policy
is. ``emulator/step_bridge.lua`` blocks inside the emulator's per-frame hook
on a named pipe, which holds the machine exactly between two frames
(decision 0008). Named pipes need macOS or Linux.
"""

from __future__ import annotations

import contextlib
import errno
import os
import select
import shutil
import subprocess
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Protocol

from sensi_player.bridge.client import Sample, parse_row
from sensi_player.bridge.joystick import NEUTRAL, Joystick
from sensi_player.bridge.launcher import REPO_ROOT, LaunchConfig, launch
from sensi_player.bridge.lua_shell import LuaShellError
from sensi_player.bridge.watch import WatchEntry, write_watch

STEP_LUA = REPO_ROOT / "emulator" / "step_bridge.lua"
# UAE options for training speed: no cycle-exact A500 timing, draw one frame in 20.
# Only for save states made with them (bridge.fast_state): switching timing in the
# middle of a match sometimes freezes the machine for good.
FAST_CONFIG = "cycle_exact false gfx_framerate 20"
BOOT_TIMEOUT_S = 20.0  # a few seconds is normal, also with eight at once
REPLY_TIMEOUT_S = 30.0
RUNNING_CHECK_FRAMES = 20


class StepperError(RuntimeError):
    """The emulator refused an order, stopped answering or exited."""


class Stepper(Protocol):
    """What an environment needs from an emulator, so tests can fake it."""

    def step(self, stick: Joystick, frames: int) -> Sample: ...

    def load_state(self, path: Path) -> Sample: ...

    def save_state(self, path: Path) -> None: ...

    def write_words(self, words: Mapping[int, int]) -> None: ...

    def is_running(self) -> bool: ...

    def close(self) -> None: ...


def step_order(stick: Joystick, frames: int) -> str:
    if frames < 1:
        raise ValueError("frames must be at least 1")
    return f"S {stick.lua_args().replace(',', ' ')} {frames}"


def load_order(path: Path, marker_addr: int) -> str:
    return f"L {marker_addr:#x} {path}"


def write_order(words: Mapping[int, int]) -> str:
    """Negative values go as two's complement, which is how the 68000 holds them."""
    return "P " + " ".join(f"{addr} {value % 65536}" for addr, value in words.items())


class PipeStepper:
    """One FS-UAE process, stepped through a pair of named pipes.

    ``marker_addr`` is a word of RAM the game does not write between two
    frames of play, such as a score. The Lua side scribbles on it just before
    a restore, so it can tell the restored memory from the old.
    """

    def __init__(
        self, launch_config: LaunchConfig, entries: Sequence[WatchEntry], marker_addr: int
    ) -> None:
        self._names = [e.name for e in entries]
        self._marker_addr = marker_addr
        self._buffer = b""
        self._replies = -1
        self._orders = -1
        self._dir = Path(tempfile.mkdtemp(prefix="sensi-step-"))
        self._proc: subprocess.Popen[bytes] | None = None
        try:
            os.mkfifo(self._dir / "orders")
            os.mkfifo(self._dir / "replies")
            watch = write_watch(entries, self._dir / "watch.txt")
            # Opened before the emulator starts: its own open waits for a reader.
            self._replies = os.open(self._dir / "replies", os.O_RDONLY | os.O_NONBLOCK)
            self._proc = launch(
                replace(
                    launch_config,
                    default_lua=STEP_LUA,
                    watch_file=watch,
                    step_dir=self._dir,
                )
            )
            self._open_orders(time.monotonic() + BOOT_TIMEOUT_S)
            self._read_row(BOOT_TIMEOUT_S)
        except BaseException:
            self.close()
            raise

    @property
    def pid(self) -> int | None:
        return None if self._proc is None else self._proc.pid

    def step(self, stick: Joystick, frames: int) -> Sample:
        """Hold ``stick`` for ``frames`` frames (50 Hz PAL) and read the last one."""
        return self._order(step_order(stick, frames))

    def load_state(self, path: Path) -> Sample:
        """Restore a save state; returns the first frame of the restored game."""
        path = path.absolute()
        if not path.is_file():
            raise FileNotFoundError(path)
        return self._order(load_order(path, self._marker_addr))

    def write_words(self, words: Mapping[int, int]) -> None:
        """Write 16-bit values to RAM between two frames.

        This changes the game, so it is for setting up a lesson or a test,
        never for a match that counts (decisions 0007 and 0010).
        """
        if not words:
            return
        written = self._ask(write_order(words))
        if written != str(len(words)):
            raise StepperError(f"wrote {written} words, expected {len(words)}")

    def is_running(self) -> bool:
        """Run a few frames and see if any RAM changes; False if the game is frozen.

        Frames go on being counted when the emulated processor is stuck, so
        nothing else shows it. Moves the match on by ``RUNNING_CHECK_FRAMES``.
        """
        before = self._ask("F")
        self.step(NEUTRAL, RUNNING_CHECK_FRAMES)
        return self._ask("F") != before

    def set_options(self, options: str) -> None:
        """Change UAE options, given as "name value name value ..."."""
        self._ask(f"C {options}")

    def save_state(self, path: Path) -> None:
        """Ask for a save state, written while the next frames run (see ``states``)."""
        self._ask(f"W {path.absolute()}")

    def close(self) -> None:
        """Stop the emulator and remove the pipes. Safe to call twice."""
        if self._orders >= 0:
            with contextlib.suppress(OSError):
                os.write(self._orders, b"Q\n")
            os.close(self._orders)
            self._orders = -1
        if self._replies >= 0:
            os.close(self._replies)
            self._replies = -1
        if self._proc is not None:
            _stop(self._proc)
            self._proc = None
        shutil.rmtree(self._dir, ignore_errors=True)

    def _ask(self, line: str) -> str:
        self._send(line)
        return self._read_answer(REPLY_TIMEOUT_S)

    def _order(self, line: str) -> Sample:
        self._send(line)
        return self._read_row(REPLY_TIMEOUT_S)

    def _send(self, line: str) -> None:
        if self._orders < 0:
            raise StepperError("the stepper is closed")
        try:
            os.write(self._orders, line.encode() + b"\n")
        except OSError as exc:
            raise StepperError(f"FS-UAE is gone: {exc}") from exc

    def _open_orders(self, deadline: float) -> None:
        """Open our writing end once the emulator has its reading end open."""
        while True:
            try:
                self._orders = os.open(self._dir / "orders", os.O_WRONLY | os.O_NONBLOCK)
                os.set_blocking(self._orders, True)
                return
            except OSError as exc:
                if exc.errno != errno.ENXIO:
                    raise
            self._check_alive()
            if time.monotonic() >= deadline:
                raise StepperError(f"FS-UAE did not run step_bridge.lua in {BOOT_TIMEOUT_S:.0f} s")
            time.sleep(0.05)

    def _read_answer(self, timeout_s: float) -> str:
        line = self._read_line(timeout_s)
        status, _, rest = line.partition(" ")
        if status != "ok":
            raise StepperError(rest or line)
        return rest

    def _read_row(self, timeout_s: float) -> Sample:
        rest = self._read_answer(timeout_s)
        try:
            return parse_row(rest, self._names)
        except LuaShellError as exc:
            raise StepperError(str(exc)) from exc

    def _read_line(self, timeout_s: float) -> str:
        deadline = time.monotonic() + timeout_s
        while b"\n" not in self._buffer:
            left = deadline - time.monotonic()
            if left <= 0:
                raise StepperError(f"no answer from FS-UAE in {timeout_s:.0f} s")
            # Short waits, so an emulator that dies is noticed at once.
            ready, _, _ = select.select([self._replies], [], [], min(left, 0.5))
            if not ready:
                self._check_alive()
                continue
            chunk = os.read(self._replies, 65536)
            if not chunk:
                raise StepperError("FS-UAE closed its pipe")
            self._buffer += chunk
        line, _, self._buffer = self._buffer.partition(b"\n")
        return line.decode()

    def _check_alive(self) -> None:
        if self._proc is not None and (code := self._proc.poll()) is not None:
            raise StepperError(f"FS-UAE exited with code {code}")


def _stop(proc: subprocess.Popen[bytes]) -> None:
    """Give the emulator a moment to quit by itself, then insist."""
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=3)
        return
    proc.terminate()
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=3)
        return
    proc.kill()
    proc.wait()
