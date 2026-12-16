import pytest

from sensi_player.bridge.joystick import FIRE, NEUTRAL, Joystick


def test_lua_args_order_is_up_down_left_right_fire() -> None:
    assert Joystick(up=True, right=True, fire=True).lua_args() == "1,0,0,1,1"
    assert NEUTRAL.lua_args() == "0,0,0,0,0"
    assert FIRE.lua_args() == "0,0,0,0,1"


@pytest.mark.parametrize("kwargs", [{"up": True, "down": True}, {"left": True, "right": True}])
def test_opposite_directions_are_refused(kwargs: dict[str, bool]) -> None:
    with pytest.raises(ValueError):
        Joystick(**kwargs)
