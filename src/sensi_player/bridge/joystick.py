"""Joystick state for Amiga game port 1, as the Lua bridge applies it."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Joystick:
    """One digital joystick reading: four directions and the fire button.

    A real stick cannot push up and down (or left and right) at once, and the
    game was never tested with it, so those combinations are refused.
    """

    up: bool = False
    down: bool = False
    left: bool = False
    right: bool = False
    fire: bool = False

    def __post_init__(self) -> None:
        if self.up and self.down:
            raise ValueError("joystick cannot be up and down at once")
        if self.left and self.right:
            raise ValueError("joystick cannot be left and right at once")

    def lua_args(self) -> str:
        """Arguments for sensi.set_input / sensi.push, in their order: u, d, l, r, f."""
        bits = (self.up, self.down, self.left, self.right, self.fire)
        return ",".join("1" if b else "0" for b in bits)


NEUTRAL = Joystick()
FIRE = Joystick(fire=True)
