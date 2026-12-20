"""High-level bridge to the game: sampled RAM rows in, joystick commands out.

The client loads ``emulator/sensi_bridge.lua`` into its own Lua shell state.
From then on FS-UAE calls that state's ``on_uae_vsync`` every frame, which
samples the watch list and applies the wanted joystick state, while the
client only reads results and changes what is wanted. Telnet latency
therefore never decides when, inside a frame, input lands.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from sensi_player.bridge.joystick import NEUTRAL, Joystick
from sensi_player.bridge.lua_shell import LuaShellError, ShellLike
from sensi_player.bridge.watch import WatchEntry

BRIDGE_LUA_VERSION = 4


@dataclass(frozen=True)
class Sample:
    """Values read in one emulated frame (50 Hz PAL).

    ``frame`` counts vsyncs since the bridge was loaded into this shell
    state, not since the emulator started.
    """

    frame: int
    values: dict[str, int]


@dataclass(frozen=True)
class Drained:
    """Rows sampled since the last drain, oldest first."""

    samples: list[Sample]
    dropped: int


def lua_string(text: str) -> str:
    """Quote text as a Lua string literal."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    if any(ch in escaped for ch in "\r\n\0"):
        raise ValueError("Lua shell strings cannot hold newlines or NUL")
    return f'"{escaped}"'


def parse_row(line: str, names: Sequence[str]) -> Sample:
    """Parse ``frame,v1,v2,...`` as printed by sensi.snapshot / sensi.drain."""
    try:
        numbers = [int(part) for part in line.split(",")]
    except ValueError as exc:
        raise LuaShellError(f"bad sample row {line!r}") from exc
    if len(numbers) != len(names) + 1:
        raise LuaShellError(
            f"sample row has {len(numbers) - 1} values, watch list has {len(names)}"
        )
    return Sample(frame=numbers[0], values=dict(zip(names, numbers[1:], strict=True)))


class BridgeClient:
    """Drive one FS-UAE instance through a Lua shell connection."""

    def __init__(self, shell: ShellLike) -> None:
        self._shell = shell
        self._names: list[str] = []

    @property
    def names(self) -> list[str]:
        return list(self._names)

    def load_bridge(self, bridge_lua: Path) -> None:
        """dofile() the bridge into this shell's Lua state and check its version."""
        self._shell.execute(f"dofile({lua_string(str(bridge_lua.resolve()))})")
        version = self._eval("sensi.VERSION")
        if version != str(BRIDGE_LUA_VERSION):
            raise LuaShellError(
                f"sensi_bridge.lua is version {version}, client expects {BRIDGE_LUA_VERSION}"
            )

    def load_watch(self, watch_file: Path, entries: Sequence[WatchEntry]) -> None:
        """Point the bridge at a watch file and check it read the same columns."""
        count = self._eval(f"sensi.load_watch({lua_string(str(watch_file.resolve()))})")
        expected = [e.name for e in entries]
        if count != str(len(expected)):
            raise LuaShellError(f"bridge loaded {count} watch entries, expected {len(expected)}")
        got = self._eval("sensi.names()").split(",") if expected else []
        if got != expected:
            raise LuaShellError(f"bridge watch order {got} differs from {expected}")
        self._names = expected

    def frame(self) -> int:
        return int(self._eval("sensi.frame"))

    def snapshot(self) -> Sample | None:
        """The latest sampled frame, or None before the first vsync."""
        line = self._eval("sensi.snapshot()")
        if line == "":
            return None
        return parse_row(line, self._names)

    def drain(self) -> Drained:
        """Every frame sampled since the last drain (up to sensi.HISTORY_MAX)."""
        lines = self._shell.execute("=sensi.drain()")
        if not lines or not lines[0].startswith("dropped="):
            raise LuaShellError(f"bad drain header {lines[:1]!r}")
        dropped = int(lines[0].removeprefix("dropped="))
        samples = [parse_row(line, self._names) for line in lines[1:] if line]
        return Drained(samples=samples, dropped=dropped)

    def dump(self, path: Path, start: int, length: int) -> Path:
        """Copy ``length`` bytes of Amiga memory from ``start`` into a file.

        The emulator writes the file itself, so the path must be one FS-UAE can
        reach; it is made absolute because the emulator's working directory may
        differ from ours.
        """
        path = path.resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        written = self._eval(f"sensi.dump({lua_string(str(path))},{start},{length})")
        if written != str(length):
            raise LuaShellError(f"dump wrote {written} bytes, expected {length}")
        return path

    def save_state(self, path: Path) -> None:
        """Ask FS-UAE to write a save state to ``path``, replacing any old file.

        The emulator writes it at its next input poll, so the file appears a
        frame or two later: wait with ``states.wait_for_file``.
        """
        self._eval(f"sensi.save_state({lua_string(str(path.resolve()))})")

    def load_state(self, path: Path) -> None:
        """Ask FS-UAE to restore ``path``; the machine switches at the next vsync.

        The stick is released and sent again afterwards, because the restored
        machine remembers the stick as it was when the state was saved.
        """
        path = path.resolve()
        if not path.is_file():
            raise FileNotFoundError(path)
        self._eval(f"sensi.load_state({lua_string(str(path))})")

    def stage(self, stick: Joystick, frames: int) -> int:
        """Add a step for the next ``load_state_staged``; returns the staged count."""
        if frames < 1:
            raise ValueError("frames must be at least 1")
        return int(self._eval(f"sensi.stage({stick.lua_args()},{frames})"))

    def clear_stage(self) -> None:
        self._eval("sensi.clear_stage()")

    def load_state_staged(self, path: Path) -> int:
        """Restore ``path`` and start the staged steps on the next vsync; returns their count.

        Restore and input start in one Lua call, so the steps keep the same
        timing against the restored game however slow the telnet link is
        compared with the emulator (it matters at warp speed).
        """
        path = path.resolve()
        if not path.is_file():
            raise FileNotFoundError(path)
        return int(self._eval(f"sensi.load_state_staged({lua_string(str(path))})"))

    def started(self) -> int | None:
        """Bridge frame on which the staged steps began, or None if not yet."""
        frame = int(self._eval("sensi.started()"))
        return None if frame < 0 else frame

    def toggle_warp(self) -> None:
        """Flip FS-UAE's warp mode (no 50 Hz frame limit); the caller keeps count."""
        self._eval("sensi.toggle_warp()")

    def wait_frames(
        self, frames: int, timeout_s: float = 10.0, sleep: Callable[[float], None] = time.sleep
    ) -> int:
        """Block until ``frames`` more vsyncs (50 Hz PAL) have run; returns the frame."""
        target = self.frame() + frames
        deadline = time.monotonic() + timeout_s
        while (now := self.frame()) < target:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"emulator stuck at frame {now}, waiting for {target}")
            sleep(0.02)
        return now

    def set_joystick(self, stick: Joystick) -> None:
        """Hold this stick state from the next frame until changed."""
        self._shell.execute(f"sensi.set_input({stick.lua_args()})")

    def release(self) -> None:
        self.set_joystick(NEUTRAL)

    def push(self, stick: Joystick, frames: int) -> int:
        """Queue a stick state held for ``frames`` frames; returns the queue length.

        Queued steps play back to back and the stick is released after the last.
        """
        if frames < 1:
            raise ValueError("frames must be at least 1")
        return int(self._eval(f"sensi.push({stick.lua_args()},{frames})"))

    def busy(self) -> int:
        """Queued steps still to play."""
        return int(self._eval("sensi.busy()"))

    def _eval(self, expr: str) -> str:
        return "\n".join(self._shell.execute("=" + expr))
