from __future__ import annotations

from typing import Any

import pytest

from sensi_player.game.ram_map import load_ram_map, parse_ram_map


def test_repo_ram_map_flattens_groups_and_teams() -> None:
    ram = load_ram_map()
    assert ram.get("camera.x").addr == 0xC0EF8C
    assert ram.get("camera.x").type == "s16"
    assert ram.get("team_a.ctrl_x").addr == 24
    assert ram.get("match.phase").verified
    assert ram.get("score.team_b").verified
    assert ram.get("team_b.controlled_player_ptr").addr == 0xC0F83C + 0x1C
    assert ram.memory_layout == "a500_slow_ram"
    names = [f.name for f in ram.fields]
    assert len(names) == len(set(names))
    assert ram.get("match.clock_tens").addr + 1 == ram.get("match.clock_units").addr
    assert ram.get("match.restart_code").addr == ram.get("match.phase").addr + 2
    carrier = ram.get("carrier.number")
    assert (carrier.ptr, carrier.addr) == (ram.get("match.ball_carrier_ptr").addr, 2)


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


def test_player_table_fields() -> None:
    from sensi_player.game.ram_map import parse_ram_map

    m = parse_ram_map(
        {
            "teams": {
                "a": {"addr": 0x1000},
                "fields": {"controlled_player_ptr": {"offset": 0x1C, "type": "u32"}},
            },
            "players": {
                "base": 0x3000,
                "count": 2,
                "record_size": 10,
                "fields": {"x": {"offset": 4, "type": "s16"}, "n": {"offset": 2, "type": "u16"}},
                "per_player": ["x"],
                "objects": {"ball": 0x2000},
                "pointed": {"held": 0x5000},
                "windows": {
                    "carrier": {"ptr": 0x4000, "from": -2, "to": 0},
                    "rec": {"base": 0x2000, "from": 0, "to": 2},
                },
            },
        }
    )
    got = [(f.name, f.ptr, f.addr) for f in m.fields if not f.name.startswith("team_a.cont")]
    assert got == [
        ("ball.x", None, 0x2004),
        ("ball.n", None, 0x2002),
        ("held.x", 0x5000, 4),
        ("held.n", 0x5000, 2),
        ("team_a.ctrl_x", 0x101C, 4),
        ("team_a.ctrl_n", 0x101C, 2),
        ("player00.x", None, 0x3004),
        ("player01.x", None, 0x300E),
        ("carrier.wm2", 0x4000, -2),
        ("carrier.w0", 0x4000, 0),
        ("rec.w0", None, 0x2000),
        ("rec.w2", None, 0x2002),
    ]


def test_a_player_field_can_be_verified_before_the_rest() -> None:
    ram_map = load_ram_map()
    assert ram_map.get("player21.cards").verified
    assert ram_map.get("player21.cards").addr == 0xC1BEE2 + 21 * 98 + 96
    assert not ram_map.get("player21.x").verified
