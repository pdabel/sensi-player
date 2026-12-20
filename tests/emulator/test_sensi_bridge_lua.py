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
  read_u16 = function(a) return hw[a] or 0 end,
  read_u8 = function(a) return hw[a] or 255 end,
}
hw = {}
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


def test_dump_writes_big_endian_bytes(tmp_path: Path) -> None:
    out_file = tmp_path / "m.bin"
    out = run_lua(
        f"""
        mem[0x100] = 0x1234; mem[0x102] = 0xABCD
        for a = 0x104, 0x100 + 2 * 3000 - 2, 2 do mem[a] = a % 65536 end
        print(sensi.dump("{out_file}", 0x100, 6000))
        print(pcall(sensi.dump, "{out_file}", 0x101, 4))
        """,
        tmp_path,
    )
    lines = out.splitlines()
    assert lines[0] == "6000"
    assert lines[1].startswith("false")
    data = out_file.read_bytes()
    assert len(data) == 6000
    assert data[:4] == bytes([0x12, 0x34, 0xAB, 0xCD])
    assert data[5998:] == (0x100 + 5998).to_bytes(2, "big")


def test_read_port1_decodes_joy1dat_and_fire(tmp_path: Path) -> None:
    out = run_lua(
        """
        print(sensi.read_port1())
        hw[0xDFF00C] = 0x0003; hw[0xBFE001] = 0x7F   -- right: bit 1 (bit 1 xor 0 = 0), fire low
        print(sensi.read_port1())
        hw[0xDFF00C] = 0x0001; hw[0xBFE001] = 0xFF   -- down: bit 1 xor bit 0
        print(sensi.read_port1())
        hw[0xDFF00C] = 0x0100                       -- up: bit 9 xor bit 8
        print(sensi.read_port1())
        hw[0xDFF00C] = 0x0200                       -- left and up
        print(sensi.read_port1())
        """,
        tmp_path,
    )
    assert out.splitlines() == [
        "0\t0\t0\t0\t0",
        "0\t0\t0\t1\t1",
        "0\t1\t0\t0\t0",
        "1\t0\t0\t0\t0",
        "1\t0\t1\t0\t0",
    ]


def test_records_only_changes_with_frame_numbers(tmp_path: Path) -> None:
    rec = tmp_path / "r.txt"
    run_lua(
        f"""
        sensi.record_open("{rec}")
        on_uae_vsync()
        hw[0xBFE001] = 0x7F; on_uae_vsync(); on_uae_vsync()
        hw[0xBFE001] = 0xFF; hw[0xDFF00C] = 0x0003; on_uae_vsync()
        """,
        tmp_path,
    )
    lines = [ln for ln in rec.read_text().splitlines() if not ln.startswith("#")]
    assert lines == ["1 0 0 0 0 0 0", "2 0 0 0 0 1 0", "4 0 0 0 1 0 0"]


def test_replay_applies_events_on_their_frames(tmp_path: Path) -> None:
    rec = tmp_path / "r.txt"
    rec.write_text("# c\n2 0 0 0 0 1\n4 0 0 1 0 0\n4 0 0 0 1 0\n6 0 0 0 0 0\n")
    out = run_lua(
        f"""
        print(sensi.load_replay("{rec}"), sensi.replay_left())
        for f = 1, 7 do
          local before = #writes
          on_uae_vsync()
          print(f, writes[before + 1] or "-", sensi.replay_left())
        end
        print(pcall(sensi.parse_replay, "5 0 0 0 0 0\\n3 0 0 0 0 0"))
        """,
        tmp_path,
    )
    lines = out.splitlines()
    assert lines[:8] == [
        "4\t4",
        "1\t-\t4",
        "2\tJOY2_FIRE_BUTTON 1\t3",
        "3\t-\t3",
        "4\tJOY2_RIGHT 1 JOY2_FIRE_BUTTON 0\t1",
        "5\t-\t1",
        "6\tJOY2_RIGHT 0\t0",
        "7\t-\t0",
    ]
    assert lines[8].startswith("false")


def test_left_mouse_is_recorded_and_replayed(tmp_path: Path) -> None:
    rec = tmp_path / "r.txt"
    run_lua(
        f"""
        sensi.record_open("{rec}")
        on_uae_vsync()
        hw[0xBFE001] = 0xBF; on_uae_vsync()   -- bit 6 low: left button down
        hw[0xBFE001] = 0xFF; on_uae_vsync()
        """,
        tmp_path,
    )
    lines = [ln for ln in rec.read_text().splitlines() if not ln.startswith("#")]
    assert lines == ["1 0 0 0 0 0 0", "2 0 0 0 0 0 1", "3 0 0 0 0 0 0"]
    out = run_lua(
        f"""
        sensi.load_replay("{rec}")
        for f = 1, 4 do on_uae_vsync() end
        for _, w in ipairs(writes) do print(w) end
        """,
        tmp_path,
    )
    assert out.splitlines() == ["JOY1_FIRE_BUTTON 1", "JOY1_FIRE_BUTTON 0"]


def test_pointer_entries_read_through_the_pointer(tmp_path: Path) -> None:
    watch = tmp_path / "w.txt"
    watch.write_text("ctrl.x *0x000300-6 s16\nctrl.y *0x000300+4 u16\n")
    out = run_lua(
        f"""
        print(sensi.load_watch("{watch}"))
        on_uae_vsync()
        print(sensi.snapshot())                  -- null pointer reads 0
        mem[0x300] = 0x00C1; mem[0x302] = 0x0010
        mem[0xC1000A] = 0xFFFE; mem[0xC10014] = 9
        on_uae_vsync()
        print(sensi.snapshot())
        """,
        tmp_path,
    )
    assert out.splitlines() == ["2", "1,0,0", "2,-2,9"]


def test_load_state_names_the_file_and_resends_the_stick(tmp_path: Path) -> None:
    state = tmp_path / "kickoff.uss"
    state.write_bytes(b"UAE")
    out = run_lua(
        f"""
        sensi.set_input(0, 0, 0, 0, 1)
        on_uae_vsync()
        sensi.load_state("{state}")
        on_uae_vsync()
        for _, w in ipairs(writes) do print(w) end
        """,
        tmp_path,
    )
    assert out.splitlines() == [
        "JOY2_FIRE_BUTTON 1",
        f"statefile {state}",
        "JOY2_UP 0 JOY2_DOWN 0 JOY2_LEFT 0 JOY2_RIGHT 0 JOY2_FIRE_BUTTON 0",
    ]


def test_save_state_removes_the_old_file_then_quick_saves(tmp_path: Path) -> None:
    state = tmp_path / "kickoff.uss"
    state.write_bytes(b"old")
    out = run_lua(
        f"""
        sensi.save_state("{state}")
        for _, w in ipairs(writes) do print(w) end
        """,
        tmp_path,
    )
    assert out.splitlines() == [f"statefile {state}", "SPC_STATESAVE 1"]
    assert not state.exists()


def test_state_paths_with_spaces_or_no_uss_are_refused(tmp_path: Path) -> None:
    out = run_lua(
        """
        print(pcall(sensi.state_command, "/a b/k.uss"))
        print(pcall(sensi.state_command, "/a/k.txt"))
        print(pcall(sensi.load_state, "/nowhere/k.uss"))
        print(#writes)
        """,
        tmp_path,
    )
    lines = out.splitlines()
    assert all(line.startswith("false") for line in lines[:3])
    assert "no save state" in lines[2]
    assert lines[3] == "0"


def test_staged_steps_start_with_the_restore_and_resend(tmp_path: Path) -> None:
    state = tmp_path / "kickoff.uss"
    state.write_bytes(b"UAE")
    out = run_lua(
        f"""
        on_uae_vsync()
        sensi.stage(0, 0, 0, 0, 0, 1)
        sensi.stage(1, 0, 0, 0, 1, 2)
        print(sensi.started())
        print(sensi.load_state_staged("{state}"))
        on_uae_vsync(); on_uae_vsync(); on_uae_vsync(); on_uae_vsync(); on_uae_vsync()
        print(sensi.started(), sensi.busy(), #sensi.staged)
        for _, w in ipairs(writes) do print(w) end
        """,
        tmp_path,
    )
    all_off = "JOY2_UP 0 JOY2_DOWN 0 JOY2_LEFT 0 JOY2_RIGHT 0 JOY2_FIRE_BUTTON 0"
    all_up_fire = "JOY2_UP 1 JOY2_DOWN 0 JOY2_LEFT 0 JOY2_RIGHT 0 JOY2_FIRE_BUTTON 1"
    assert out.splitlines() == [
        "-1",
        "2",
        "2\t0\t0",
        f"statefile {state}",
        all_off,  # frame 2: first step, sent whole (resend 1 of 3)
        all_up_fire,  # frames 3-4 hold up+fire, still resent
        all_up_fire,
        "JOY2_UP 0 JOY2_FIRE_BUTTON 0",  # frame 5: queue done, stick let go
    ]


def test_stage_needs_frames_and_warp_toggles(tmp_path: Path) -> None:
    out = run_lua(
        """
        print(pcall(sensi.stage, 0, 0, 0, 0, 1, 0))
        print(sensi.stage(0, 0, 0, 0, 1, 3), sensi.clear_stage(), #sensi.staged)
        sensi.toggle_warp()
        print(writes[1])
        """,
        tmp_path,
    )
    lines = out.splitlines()
    assert lines[0].startswith("false")
    assert lines[1:] == ["1\tok\t0", "SPC_WARP 1"]
