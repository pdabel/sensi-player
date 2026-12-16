from __future__ import annotations

import importlib.util
import io
import sys
from pathlib import Path
from types import ModuleType

import pytest

from sensi_player.bots.ball_chaser import BallChaser
from sensi_player.bridge.client import Sample
from sensi_player.bridge.joystick import Joystick
from sensi_player.game.ram_map import load_ram_map

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ball_chaser.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ball_chaser_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["ball_chaser_script"] = module
    spec.loader.exec_module(module)
    return module


bc = _load()
RAM = load_ram_map()
BASE = RAM.player_base or 0


def sample(frame: int, ball_x: int) -> Sample:
    names = [e.name for e in bc.watch_entries(RAM)]
    v = dict.fromkeys(names, 0)
    v.update(
        {
            "team_a.human_flag": 1,
            "team_a.controlled_player_ptr": BASE + 3 * 98,
            "team_a.ctrl_x": 250,
            "team_a.ctrl_y": 300,
            "ball.x": ball_x,
            "ball.y": 300,
            "goal_top.x": 268,
            "goal_top.y": 49,
            "goal_bottom.x": 268,
            "goal_bottom.y": 698,
            "player00.y": 60,
            "match.phase": 100,
        }
    )
    return Sample(frame, v)


class FakeClient:
    def __init__(self) -> None:
        self.frame = 0
        self.sticks: list[Joystick] = []

    def snapshot(self) -> Sample:
        self.frame += 1
        return sample(self.frame, 300 if self.frame < 3 else 200)

    def set_joystick(self, stick: Joystick) -> None:
        self.sticks.append(stick)


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def test_play_sends_only_changes_and_logs() -> None:
    client, clock, log = FakeClient(), Clock(), io.StringIO()
    n = bc.play(client, BallChaser(), "a", RAM, 0.2, log, clock=clock, sleep=clock.sleep)
    assert n == 5
    assert client.sticks == [Joystick(right=True), Joystick(left=True)]
    rows = log.getvalue().splitlines()
    assert rows[0].startswith("frame,phase")
    assert rows[1].endswith(",right,0,0,a")


def test_human_side() -> None:
    s = sample(1, 0)
    assert bc.human_side(s) == "a"
    s.values["team_b.human_flag"] = 1
    with pytest.raises(RuntimeError):
        bc.human_side(s)
    s.values["team_a.human_flag"] = 2
    assert bc.human_side(s) == "b"
    assert bc.stick_text(Joystick(up=True, fire=True)) == "up+fire"


class SwappingClient(FakeClient):
    """Human flags swap after two frames, as they do at half time."""

    def snapshot(self) -> Sample:
        s = super().snapshot()
        if self.frame > 2:
            s.values["team_a.human_flag"] = 2
            s.values["team_b.human_flag"] = 1
        return s


def test_play_auto_follows_half_time_swap() -> None:
    client, clock, log = SwappingClient(), Clock(), io.StringIO()
    bc.play(client, BallChaser(), "auto", RAM, 0.2, log, clock=clock, sleep=clock.sleep)
    sides = [row.rsplit(",", 1)[1] for row in log.getvalue().splitlines()[1:]]
    assert sides[:2] == ["a", "a"] and set(sides[2:]) == {"b"}
