"""Fixtures that stand in for FS-UAE's Lua shell without the emulator."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from sensi_player.bridge.lua_shell import LuaShell

FAKE_SHELL = Path(__file__).with_name("fake_shell.lua")


class PipeSocket:
    """Socket-shaped wrapper over a subprocess's stdin and stdout."""

    def __init__(self, proc: subprocess.Popen[bytes]) -> None:
        assert proc.stdin is not None and proc.stdout is not None
        self._proc = proc
        self._stdin = proc.stdin
        self._stdout_fd = proc.stdout.fileno()

    def sendall(self, data: bytes, /) -> None:
        self._stdin.write(data)
        self._stdin.flush()

    def recv(self, bufsize: int, /) -> bytes:
        return os.read(self._stdout_fd, bufsize)

    def close(self) -> None:
        if not self._stdin.closed:
            self._stdin.close()
        self._proc.wait(timeout=5)


@pytest.fixture
def lua_shell() -> Iterator[LuaShell]:
    """A LuaShell talking to fake_shell.lua under a real Lua 5.2."""
    lua = shutil.which("lua5.2")
    if lua is None:
        pytest.skip("lua5.2 not installed")
    proc = subprocess.Popen([lua, str(FAKE_SHELL)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    shell = LuaShell(PipeSocket(proc))
    shell.handshake()
    yield shell
    shell.close()
