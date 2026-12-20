from __future__ import annotations

from pathlib import Path

import pytest

from sensi_player.bridge.client import BridgeClient, lua_string, parse_row
from sensi_player.bridge.joystick import FIRE, Joystick
from sensi_player.bridge.lua_shell import LuaShell, LuaShellError
from sensi_player.bridge.watch import WatchEntry, write_watch

BRIDGE_LUA = Path(__file__).resolve().parents[2] / "emulator" / "sensi_bridge.lua"
ENTRIES = [WatchEntry("ball.x", 0x200, "s16"), WatchEntry("ball.y", 0x202, "u16")]


@pytest.fixture
def client(lua_shell: LuaShell, tmp_path: Path) -> BridgeClient:
    c = BridgeClient(lua_shell)
    c.load_bridge(BRIDGE_LUA)
    c.load_watch(write_watch(ENTRIES, tmp_path / "w.txt"), ENTRIES)
    return c


def test_lua_string_escapes() -> None:
    assert lua_string('C:\\a "b"') == '"C:\\\\a \\"b\\""'
    with pytest.raises(ValueError):
        lua_string("a\nb")


def test_parse_row_checks_width() -> None:
    assert parse_row("3,-1,2", ["a", "b"]).values == {"a": -1, "b": 2}
    with pytest.raises(LuaShellError):
        parse_row("3,1", ["a", "b"])
    with pytest.raises(LuaShellError):
        parse_row("3,x,1", ["a", "b"])


def test_snapshot_and_drain_follow_frames(client: BridgeClient, lua_shell: LuaShell) -> None:
    assert client.snapshot() is None
    lua_shell.execute("mem[0x200] = 0xFFF0; mem[0x202] = 5; tick(1)")
    lua_shell.execute("mem[0x202] = 6; tick(1)")
    snap = client.snapshot()
    assert snap is not None
    assert (snap.frame, snap.values) == (2, {"ball.x": -16, "ball.y": 6})
    drained = client.drain()
    assert drained.dropped == 0
    assert [(s.frame, s.values["ball.y"]) for s in drained.samples] == [(1, 5), (2, 6)]
    assert client.drain().samples == []
    assert client.frame() == 2


def test_joystick_commands_reach_write_config(client: BridgeClient, lua_shell: LuaShell) -> None:
    client.set_joystick(Joystick(up=True, fire=True))
    lua_shell.execute("tick(1)")
    client.release()
    lua_shell.execute("tick(1)")
    assert client.push(FIRE, 2) == 1
    assert client.busy() == 1
    lua_shell.execute("tick(3)")
    assert client.busy() == 0
    writes = lua_shell.execute("for _, w in ipairs(writes) do print(w) end")
    assert writes == [
        "JOY2_UP 1 JOY2_FIRE_BUTTON 1",
        "JOY2_UP 0 JOY2_FIRE_BUTTON 0",
        "JOY2_FIRE_BUTTON 1",
        "JOY2_FIRE_BUTTON 0",
    ]


def test_push_needs_a_positive_frame_count(client: BridgeClient) -> None:
    with pytest.raises(ValueError):
        client.push(FIRE, 0)


def test_watch_mismatch_is_detected(lua_shell: LuaShell, tmp_path: Path) -> None:
    c = BridgeClient(lua_shell)
    c.load_bridge(BRIDGE_LUA)
    path = write_watch(ENTRIES, tmp_path / "w.txt")
    with pytest.raises(LuaShellError, match="expected 1"):
        c.load_watch(path, ENTRIES[:1])


class StubShell:
    def __init__(self, replies: dict[str, list[str]]) -> None:
        self.replies = replies

    def execute(self, line: str) -> list[str]:
        return self.replies.get(line, [])


def test_version_mismatch_is_detected() -> None:
    c = BridgeClient(StubShell({"=sensi.VERSION": ["99"]}))
    with pytest.raises(LuaShellError, match="version 99"):
        c.load_bridge(BRIDGE_LUA)


def test_bad_drain_header_is_detected() -> None:
    with pytest.raises(LuaShellError, match="drain header"):
        BridgeClient(StubShell({"=sensi.drain()": ["oops"]})).drain()


def test_dump_copies_memory_to_a_file(
    client: BridgeClient, lua_shell: LuaShell, tmp_path: Path
) -> None:
    lua_shell.execute("mem[0x300] = 0xBEEF; mem[0x302] = 0x0102")
    out = client.dump(tmp_path / "d" / "m.bin", 0x300, 4)
    assert out.read_bytes() == bytes([0xBE, 0xEF, 0x01, 0x02])


def test_dump_short_write_is_detected(tmp_path: Path) -> None:
    path = (tmp_path / "m.bin").resolve()
    c = BridgeClient(StubShell({f'=sensi.dump("{path}",0,4)': ["2"]}))
    with pytest.raises(LuaShellError, match="wrote 2"):
        c.dump(path, 0, 4)


def test_save_and_load_state_reach_write_config(
    client: BridgeClient, lua_shell: LuaShell, tmp_path: Path
) -> None:
    state = tmp_path / "k.uss"
    client.save_state(state)
    state.write_bytes(b"UAE")
    client.load_state(state)
    writes = lua_shell.execute("for _, w in ipairs(writes) do print(w) end")
    assert writes == [f"statefile {state}", "SPC_STATESAVE 1", f"statefile {state}"]


def test_load_state_needs_the_file(client: BridgeClient, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        client.load_state(tmp_path / "missing.uss")


def test_wait_frames_returns_once_enough_vsyncs_ran(
    client: BridgeClient, lua_shell: LuaShell
) -> None:
    lua_shell.execute("tick(3)")
    assert client.wait_frames(2, sleep=lambda s: lua_shell.execute("tick(1)")) == 5


def test_staged_restore_reports_its_start_frame(
    client: BridgeClient, lua_shell: LuaShell, tmp_path: Path
) -> None:
    state = tmp_path / "k.uss"
    state.write_bytes(b"UAE")
    assert client.stage(FIRE, 2) == 1
    assert client.load_state_staged(state) == 1
    assert client.started() is None
    lua_shell.execute("tick(3)")
    assert client.started() == 1
    client.toggle_warp()
    writes = lua_shell.execute("for _, w in ipairs(writes) do print(w) end")
    assert writes[0] == f"statefile {state.resolve()}"
    assert writes[-1] == "SPC_WARP 1"


def test_stage_needs_frames_and_staged_restore_needs_the_file(
    client: BridgeClient, tmp_path: Path
) -> None:
    with pytest.raises(ValueError):
        client.stage(FIRE, 0)
    client.clear_stage()
    with pytest.raises(FileNotFoundError):
        client.load_state_staged(tmp_path / "missing.uss")
