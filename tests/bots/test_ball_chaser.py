from __future__ import annotations

from dataclasses import replace

from sensi_player.bots.ball_chaser import BallChaser, ChaserConfig, stick_towards
from sensi_player.bridge.joystick import NEUTRAL, Joystick
from sensi_player.game.state import GameState, Point

BASE = GameState(
    frame=0,
    phase=100,
    ball=Point(300, 400),
    me=Point(250, 300),
    my_record=3,
    carrier_record=14,
    attack_goal=Point(268, 698),
    own_goal=Point(268, 49),
    score_us=0,
    score_them=0,
)


def test_stick_snaps_to_eight_directions() -> None:
    assert stick_towards(Point(10, 0), 4) == Joystick(right=True)
    assert stick_towards(Point(-10, 9), 4) == Joystick(left=True, down=True)
    assert stick_towards(Point(-10, -2), 4) == Joystick(left=True)
    assert stick_towards(Point(1, -1), 4) == NEUTRAL
    assert stick_towards(Point(0, 10), 4, down_is_plus_y=False) == Joystick(up=True)


def test_runs_at_the_ball() -> None:
    assert BallChaser().decide(BASE) == Joystick(right=True, down=True)


def test_dribbles_towards_goal_then_shoots() -> None:
    bot = BallChaser(ChaserConfig(shoot_frames=3))
    mine = replace(BASE, carrier_record=3, ball=Point(252, 305))
    assert bot.decide(mine) == Joystick(down=True)
    close = replace(mine, me=Point(270, 620), ball=Point(270, 625))
    assert bot.decide(close) == Joystick(down=True, fire=True)
    assert bot.decide(close) == Joystick(down=True, fire=True)
    assert bot.decide(close) == Joystick(down=True, fire=True)
    assert bot.decide(replace(close, ball=Point(270, 660))) == Joystick(down=True)


def test_last_toucher_far_from_ball_chases_again() -> None:
    gone = replace(BASE, carrier_record=3)
    assert BallChaser().decide(gone) == Joystick(right=True, down=True)


def test_dead_ball_taps_fire_only_when_ours() -> None:
    bot = BallChaser()
    dead = replace(BASE, phase=4, carrier_record=15, frame=100, ball=Point(255, 305))
    assert bot.decide(dead) == Joystick(down=True, fire=True)
    assert bot.decide(replace(dead, frame=110)) == Joystick(down=True)
    assert bot.decide(replace(dead, ball=Point(400, 500))) == Joystick(down=True)
    assert bot.decide(replace(BASE, me=None, my_record=None)) == NEUTRAL
