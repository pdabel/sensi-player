"""Client for the telnet Lua shell that the tetracorp patch adds to FS-UAE 3.1.66.

The shell is line based: FS-UAE sends a greeting, then a ``"> "`` prompt; each
line we send runs as one Lua chunk and its printed output comes back before
the next prompt. Errors come back as lines starting with ``ERROR:``. A line
starting with ``=`` is rewritten to ``return ...``, so ``=x`` prints ``x``.

Limits taken from the patch source (``libfsemu/src/emu/lua_shell.c``): a
command buffer of 256 bytes, of which 7 are reserved, so a line may hold at
most 249 bytes including the newline we add.
"""

from __future__ import annotations

import contextlib
import re
import socket
from dataclasses import dataclass
from typing import Protocol

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 6800
PROMPT = b"> "
MAX_LINE_BYTES = 248
_GREETING = re.compile(r"FS-UAE (\S+) Lua (\S+)")


class LuaShellError(Exception):
    """The shell reported a Lua error, or the connection failed."""


class SocketLike(Protocol):
    """The part of ``socket.socket`` the shell uses, so tests can fake it."""

    def sendall(self, data: bytes, /) -> None: ...

    def recv(self, bufsize: int, /) -> bytes: ...

    def close(self) -> None: ...


class ShellLike(Protocol):
    """What higher layers need from a shell: run one line, get its output lines."""

    def execute(self, line: str) -> list[str]: ...


@dataclass(frozen=True)
class ShellVersion:
    fs_uae: str
    lua: str


class LuaShell:
    """One connection to the Lua shell. Each connection has its own Lua state."""

    def __init__(self, sock: SocketLike) -> None:
        self._sock = sock
        self._buffer = b""
        self.version: ShellVersion | None = None

    @classmethod
    def connect(
        cls, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, timeout_s: float = 5.0
    ) -> LuaShell:
        try:
            sock = socket.create_connection((host, port), timeout=timeout_s)
        except OSError as exc:
            raise LuaShellError(f"cannot connect to Lua shell at {host}:{port}: {exc}") from exc
        shell = cls(sock)
        shell.handshake()
        return shell

    def handshake(self) -> ShellVersion:
        """Read the greeting and first prompt; fail early on a non-Lua server."""
        greeting = self._read_until_prompt().decode("utf-8", errors="replace")
        match = _GREETING.search(greeting)
        if match is None:
            raise LuaShellError(f"unexpected greeting from Lua shell: {greeting!r}")
        self.version = ShellVersion(fs_uae=match.group(1), lua=match.group(2))
        return self.version

    def execute(self, line: str) -> list[str]:
        """Run one line of Lua and return its output lines.

        Raises ``LuaShellError`` if the shell answers with an ``ERROR:`` line.
        """
        if "\n" in line or "\r" in line:
            raise ValueError("the Lua shell takes one line per command")
        data = line.encode("utf-8")
        if len(data) > MAX_LINE_BYTES:
            raise ValueError(f"command is {len(data)} bytes; the shell takes {MAX_LINE_BYTES}")
        try:
            self._sock.sendall(data + b"\n")
        except OSError as exc:
            raise LuaShellError(f"send failed: {exc}") from exc
        raw = self._read_until_prompt().decode("utf-8", errors="replace")
        lines = [part.rstrip("\r") for part in raw.split("\n")]
        if lines and lines[-1] == "":
            lines.pop()
        for out in lines:
            if out.startswith("ERROR:"):
                raise LuaShellError(f"{out} (command: {line})")
        return lines

    def eval(self, expr: str) -> str:
        """Evaluate one expression and return its printed value as one string."""
        return "\n".join(self.execute("=" + expr))

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self._sock.sendall(b"quit()\n")
        self._sock.close()

    def __enter__(self) -> LuaShell:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _read_until_prompt(self) -> bytes:
        while not self._buffer.endswith(PROMPT):
            try:
                chunk = self._sock.recv(4096)
            except TimeoutError as exc:
                raise LuaShellError("timed out waiting for the Lua shell prompt") from exc
            except OSError as exc:
                raise LuaShellError(f"receive failed: {exc}") from exc
            if not chunk:
                raise LuaShellError("Lua shell closed the connection")
            self._buffer += chunk
        out = self._buffer[: -len(PROMPT)]
        self._buffer = b""
        return out
