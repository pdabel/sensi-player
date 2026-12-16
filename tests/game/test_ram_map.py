from __future__ import annotations

from typing import Any

import pytest

from sensi_player.game.ram_map import load_ram_map, parse_ram_map


def test_repo_ram_map_flattens_groups_and_teams() -> None:
    ram = load_ram_map()
    assert ram.get("camera.x").addr == 0xC0EF8C
    assert ram.get("camera.x").type == "s16"
    assert ram.get("team_a.ctrl_x").addr == 24
    assert ram.get("match.phase").conflict
    assert ram.get("score.team_b").verified
    assert ram.get("team_b.controlled_player_ptr").addr == 0xC0F83C + 0x1C
    assert ram.memory_layout == "a500_slow_ram"
    names = [f.name for f in ram.fields]
    assert len(names) == len(set(names))
    assert "match.clock" not in names


def test_select_keeps_requested_order() -> None:
    ram = load_ram_map()
    assert [f.name for f in ram.select(["camera.y", "camera.x"])] == ["camera.y", "camera.x"]
    assert len(ram.select(None)) == len(ram.fields)
    with pytest.raises(KeyError):
        ram.select(["ball.w"])


def test_team_fields_inherit_block_verification() -> None:
    data: dict[str, Any] = {
        "teams": {
            "a": {"addr": 0x100, "verified": True},
            "fields": {"flag": {"offset": 4, "type": "u16"}},
        }
    }
    (field,) = parse_ram_map(data).fields
    assert (field.name, field.addr, field.verified) == ("team_a.flag", 0x104, True)


def test_regions_are_parsed() -> None:
    from sensi_player.game.ram_map import load_ram_map

    regions = {r.name: r for r in load_ram_map().regions}
    assert regions["slow"].start == 0xC00000
    assert regions["slow"].contains(0xC0EF84)
    assert not regions["chip"].contains(0xC0EF84)


def test_player_fields_go_through_team_pointers() -> None:
    from sensi_player.game.ram_map import parse_ram_map

    m = parse_ram_map(
        {
            "teams": {
                "a": {"addr": 0x1000},
                "fields": {"controlled_player_ptr": {"offset": 0x1C, "type": "u32"}},
            },
            "players": {
                "fields": {"x": {"offset": -6, "type": "s16"}, "z": None},
                "windows": {"carrier": {"ptr": 0x2000, "from": -2, "to": 2}},
            },
        }
    )
    got = [(f.name, f.ptr, f.addr) for f in m.fields if f.ptr is not None]
    assert got == [
        ("team_a.ctrl_x", 0x101C, -6),
        ("carrier.wm2", 0x2000, -2),
        ("carrier.w0", 0x2000, 0),
        ("carrier.w2", 0x2000, 2),
    ]
