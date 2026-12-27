"""The 18 moves the policy can make: 8 directions or none, with fire up or down.

Directions are in the attack frame (``game.match_view``), so "forward" is
towards the goal we attack in both halves. This module turns them back into
the stick the Amiga sees.
"""

from __future__ import annotations

from sensi_player.bridge.joystick import Joystick

# (right, forward), each -1, 0 or 1
DIRECTIONS: tuple[tuple[int, int], ...] = (
    (0, 0),
    (0, 1),
    (1, 1),
    (1, 0),
    (1, -1),
    (0, -1),
    (-1, -1),
    (-1, 0),
    (-1, 1),
)
ACTION_COUNT = 2 * len(DIRECTIONS)


def action_index(right: int, forward: int, fire: bool) -> int:
    return DIRECTIONS.index((right, forward)) + (len(DIRECTIONS) if fire else 0)


def action_to_stick(action: int, side: str) -> Joystick:
    """The stick for ``action`` when we play as team block ``side`` ("a" or "b").

    Block A attacks the bottom goal, so its forward is stick down and its
    right is stick left; block B attacks the top one.
    """
    if not 0 <= action < ACTION_COUNT:
        raise ValueError(f"action {action} is not in 0..{ACTION_COUNT - 1}")
    fire, direction = divmod(action, len(DIRECTIONS))
    right, forward = DIRECTIONS[direction]
    if side == "a":
        right, forward = -right, -forward
    return Joystick(
        up=forward > 0, down=forward < 0, left=right < 0, right=right > 0, fire=fire == 1
    )
