"""The FS-UAE config picks up a joystick, and our stick mappings point the right way."""

from __future__ import annotations

import configparser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
F101 = "mayflash_arcade_fightstick_f101_18_6_0_0_macos.conf"

# SDL's macOS GameController driver numbers these alphabetically.
AXES = ["left x", "left y", "left trigger", "right x", "right y", "right trigger"]
DPAD_BUTTONS = {7: "down", 8: "left", 9: "right", 10: "up"}


def _read(path: Path) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(path.read_text())
    return parser


def _f101() -> configparser.ConfigParser:
    fs_uae = _read(ROOT / "configs" / "sensi.fs-uae")["fs-uae"]
    return _read(ROOT / fs_uae["controllers_dir"] / F101)


def test_port_1_uses_a_joystick_when_there_is_one() -> None:
    assert _read(ROOT / "configs" / "sensi.fs-uae")["fs-uae"]["joystick_port_1"] == "auto"


def test_f101_up_is_the_positive_y_axis() -> None:
    amiga = _f101()["amiga"]
    for side in ("left", "right"):
        x, y = AXES.index(f"{side} x"), AXES.index(f"{side} y")
        assert (amiga[f"axis_{x}_neg"], amiga[f"axis_{x}_pos"]) == ("left", "right")
        assert (amiga[f"axis_{y}_neg"], amiga[f"axis_{y}_pos"]) == ("down", "up")


def test_f101_direction_pad_steers_and_does_not_fire() -> None:
    amiga = _f101()["amiga"]
    assert {b: amiga[f"button_{b}"] for b in DPAD_BUTTONS} == DPAD_BUTTONS


def test_f101_file_name_matches_its_counts() -> None:
    sdl = _f101()["sdl"]
    counts = "_".join(sdl[k] for k in ("buttons", "axes", "hats", "balls"))
    assert F101.endswith(f"_{counts}_macos.conf")
