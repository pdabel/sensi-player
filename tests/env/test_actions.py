from __future__ import annotations

import pytest

from sensi_player.bridge.joystick import NEUTRAL, Joystick
from sensi_player.env.actions import ACTION_COUNT, action_index, action_to_stick


def test_eighteen_different_sticks() -> None:
    assert ACTION_COUNT == 18
    for side in "ab":
        assert len({action_to_stick(a, side) for a in range(ACTION_COUNT)}) == 18
    assert action_to_stick(0, "a") == NEUTRAL


def test_forward_follows_the_end_we_attack() -> None:
    forward = action_index(0, 1, fire=False)
    assert action_to_stick(forward, "a") == Joystick(down=True)  # block A attacks the bottom
    assert action_to_stick(forward, "b") == Joystick(up=True)
    right_fire = action_index(1, 0, fire=True)
    assert action_to_stick(right_fire, "a") == Joystick(left=True, fire=True)
    assert action_to_stick(right_fire, "b") == Joystick(right=True, fire=True)


def test_refuses_unknown_actions() -> None:
    with pytest.raises(ValueError):
        action_to_stick(18, "a")
