"""Run the emulator Lua under a stock Lua 5.2 with a fake ``uae`` table.

FS-UAE 3.1.66 bundles Lua 5.2, so a system lua5.2 catches syntax the patch's
interpreter would reject. The tests skip when no Lua 5.2 is installed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

EMULATOR = Path(__file__).resolve().parents[2] / "emulator"
LUA = shutil.which("lua5.2")
pytestmark = pytest.mark.skipif(LUA is None, reason="lua5.2 not installed")

FAKE_UAE = """
mem = {}
writes = {}
uae = {
  peek_u16 = function(a) assert(a % 2 == 0, "odd peek"); return mem[a] or 0 end,
  write_config = function(s) writes[#writes + 1] = s; return "" end,
}
"""


def run_lua(body: str, tmp_path: Path, env: dict[str, str] | None = None) -> str:
    script = tmp_path / "t.lua"
    script.write_text(FAKE_UAE + f'dofile("{EMULATOR / "sensi_bridge.lua"}")\n' + body)
    assert LUA is not None
    result = subprocess.run(
        [LUA, str(script)],
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})},
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_reads_each_type_big_endian(tmp_path: Path) -> None:
    out = run_lua(
        """
        mem[0x100] = 0xFFFE; mem[0x102] = 0x1234; mem[0x104] = 0x8000
        print(sensi.read(0x100, "u16"), sensi.read(0x100, "s16"))
        print(sensi.read(0x100, "u8"), sensi.read(0x101, "u8"), sensi.read(0x101, "s8"))
        print(string.format("%x", sensi.read(0x100, "u32")), sensi.read(0x104, "s16"))
        print(sensi.read(0x104, "s32"))
        """,
        tmp_path,
    )
    assert out.split("\n")[:4] == [
        "65534\t-2",
        "255\t254\t-2",
        "fffe1234\t-32768",
        str(0x80000000 - 2**32),
    ]


def test_parse_watch_skips_comments_and_rejects_bad_types(tmp_path: Path) -> None:
    out = run_lua(
        """
        local e = sensi.parse_watch("# head\\nball.x 0xc0ef84 s16\\n\\nscore.a 0xc0efcc u16 # c\\n")
        print(#e, e[1].name, e[1].addr, e[2].type)
        print(pcall(sensi.parse_watch, "x 0x10 f32"))
        """,
        tmp_path,
    )
    lines = out.splitlines()
    assert lines[0] == f"2\tball.x\t{0xC0EF84}\tu16"
    assert lines[1].startswith("false")


def test_frames_sample_snapshot_and_drain(tmp_path: Path) -> None:
    watch = tmp_path / "w.txt"
    watch.write_text("ball.x 0x200 s16\nball.y 0x202 u16\n")
    out = run_lua(
        f"""
        print(sensi.snapshot() == "")
        print(sensi.load_watch("{watch}"), sensi.names())
        mem[0x200] = 0xFFFF; mem[0x202] = 7
        on_uae_vsync()
        mem[0x202] = 8
        on_uae_vsync()
        print(sensi.snapshot())
        print(sensi.drain())
        print(sensi.drain())
        """,
        tmp_path,
    )
    assert out.splitlines() == [
        "true",
        "2\tball.x,ball.y",
        "2,-1,8",
        "dropped=0",
        "1,-1,7",
        "2,-1,8",
        "dropped=0",
    ]


def test_history_is_bounded_and_counts_drops(tmp_path: Path) -> None:
    watch = tmp_path / "w.txt"
    watch.write_text("a 0x200 u16\n")
    out = run_lua(
        f"""
        sensi.load_watch("{watch}")
        sensi.HISTORY_MAX = 2
        for i = 1, 5 do on_uae_vsync() end
        print(sensi.drain())
        """,
        tmp_path,
    )
    assert out.splitlines() == ["dropped=3", "4,0", "5,0"]


def test_input_only_sends_changes(tmp_path: Path) -> None:
    out = run_lua(
        """
        on_uae_vsync()
        sensi.set_input(1, 0, 0, 1, 1)
        on_uae_vsync(); on_uae_vsync()
        sensi.set_input(1, 0, 0, 0, 0)
        on_uae_vsync()
        for _, w in ipairs(writes) do print(w) end
        """,
        tmp_path,
    )
    assert out.splitlines() == [
        "JOY2_UP 1 JOY2_RIGHT 1 JOY2_FIRE_BUTTON 1",
        "JOY2_RIGHT 0 JOY2_FIRE_BUTTON 0",
    ]


def test_queued_steps_are_frame_exact_then_release(tmp_path: Path) -> None:
    out = run_lua(
        """
        sensi.push(0, 0, 0, 0, 1, 2)
        sensi.push(0, 0, 1, 0, 0, 1)
        for f = 1, 5 do
          local before = #writes
          on_uae_vsync()
          print(f, writes[before + 1] or "-", sensi.busy())
        end
        """,
        tmp_path,
    )
    assert out.splitlines() == [
        "1\tJOY2_FIRE_BUTTON 1\t2",
        "2\t-\t1",
        "3\tJOY2_LEFT 1 JOY2_FIRE_BUTTON 0\t0",
        "4\tJOY2_LEFT 0\t0",
        "5\t-\t0",
    ]


def test_default_lua_prints_ball_position(tmp_path: Path) -> None:
    watch = tmp_path / "w.txt"
    watch.write_text("ball.x 0x200 s16\nball.y 0x202 s16\nscore.a 0x204 u16\n")
    script = tmp_path / "d.lua"
    script.write_text(
        FAKE_UAE
        + f'dofile("{EMULATOR / "default.lua"}")\n'
        + "mem[0x200] = 100; mem[0x202] = 0xFFF6\non_uae_vsync(); on_uae_vsync()\n"
    )
    assert LUA is not None
    result = subprocess.run(
        [LUA, str(script)],
        capture_output=True,
        text=True,
        env={**os.environ, "SENSI_WATCH": str(watch), "SENSI_PRINT_EVERY": "2"},
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        f"sensi: watching 3 addresses from {watch}",
        "sensi: frame=2 ball.x=100 ball.y=-10",
    ]
