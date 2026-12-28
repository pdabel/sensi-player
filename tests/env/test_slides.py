from __future__ import annotations

from sensi_player.env.slides import SlideMender, slide_fields
from sensi_player.game.ram_map import load_ram_map


def test_only_a_man_lying_still_with_a_far_target_is_mended() -> None:
    ram = load_ram_map()
    row = {f.name: 0 for f in slide_fields(ram)}
    row |= {f"player{k:02d}.{axis}": 300 for k in range(22) for axis in "xy"}
    row |= {f"player{k:02d}.target_{axis}": 300 for k in range(22) for axis in "xy"}
    mender = SlideMender(ram)
    assert mender.words(row) == {}

    down = {"player05.state": 0x0101, "player05.x": 362, "player05.y": 180}
    down |= {"player05.target_x": 1313, "player05.target_y": -771}
    x, y = (ram.get(f"player05.target_{axis}").addr for axis in "xy")
    assert mender.words({**row, **down}) == {x: 362, y: 180}
    assert mender.words({**row, **down, "player05.speed": 900}) == {}  # still sliding
    assert mender.words({**row, **down, "player05.state": 0x0001}) == {}  # up and running
