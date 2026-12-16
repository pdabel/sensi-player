from __future__ import annotations

from typing import Any

import pytest

from sensi_player.game.ram_map import load_ram_map, parse_ram_map


def test_repo_ram_map_flattens_groups_and_teams() -> None:
    ram = load_ram_map()
    assert ram.get("ball.x").addr == 0xC0EF84
    assert ram.get("ball.x").type == "s16"
    assert ram.get("match.phase").conflict
    assert ram.get("score.team_b").verified
    assert ram.get("team_b.controlled_player_ptr").addr == 0xC0F83C + 0x1C
    assert ram.memory_layout == "a500_slow_ram"
    names = [f.name for f in ram.fields]
    assert len(names) == len(set(names))
    assert "match.clock" not in names


def test_select_keeps_requested_order() -> None:
    ram = load_ram_map()
    assert [f.name for f in ram.select(["ball.y", "ball.x"])] == ["ball.y", "ball.x"]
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


def test_player_records_expand_to_fields() -> None:
    from sensi_player.game.ram_map import parse_ram_map

    m = parse_ram_map(
        {
            "players": {
                "base": 0x100,
                "count": 2,
                "record_size": 10,
                "fields": {"x": {"offset": 2, "type": "s16"}, "z": None},
            }
        }
    )
    assert [(f.name, f.addr) for f in m.fields] == [("player00.x", 0x102), ("player01.x", 0x10C)]
