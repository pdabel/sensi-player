from __future__ import annotations

from dataclasses import replace

from sensi_player.bots.fouler import Fouler, FoulerConfig
from sensi_player.bridge.joystick import NEUTRAL, Joystick
from sensi_player.game.restarts import RestartKind
from sensi_player.game.state import GameState, Point

# Their man at (300, 400) runs down the pitch with the ball just ahead of him.
BASE = GameState(
    frame=0,
    phase=100,
    ball=Point(300, 406),
    me=Point(300, 300),
    my_record=3,
    carrier_record=14,
    attack_goal=Point(304, 698),
    own_goal=Point(304, 49),
    score_us=0,
    score_them=0,
    opponents=(Point(300, 400), Point(100, 100)),
)
SLIDE = Joystick(down=True, fire=True)


def test_runs_at_the_man_nearest_the_ball_without_sliding_early() -> None:
    assert Fouler().decide(BASE) == Joystick(down=True)


def test_slides_from_behind_then_waits_before_the_next_slide() -> None:
    bot = Fouler()
    near = replace(BASE, me=Point(300, 375))
    assert bot.decide(near) == SLIDE
    # The direction is held even if the man has moved.
    assert bot.decide(replace(near, frame=4, opponents=(Point(330, 375),))) == SLIDE
    assert bot.decide(replace(near, frame=6)) == Joystick(down=True)
    assert bot.decide(replace(near, frame=44)) == Joystick(down=True)
    assert bot.decide(replace(near, frame=45)) == SLIDE
    assert bot.slides == 2


def test_goes_round_him_from_the_ball_side_until_patience_runs_out() -> None:
    bot = Fouler(FoulerConfig(patience_frames=100))
    front = replace(BASE, me=Point(300, 425))
    assert bot.decide(front).fire is False
    assert bot.decide(replace(front, frame=99)).fire is False
    assert bot.decide(replace(front, frame=100)) == Joystick(up=True, fire=True)


def test_with_the_ball_stands_still_then_kicks_it_away() -> None:
    bot = Fouler(FoulerConfig(hold_frames=150))
    mine = replace(BASE, me=Point(300, 402), carrier_record=3)
    assert bot.decide(mine) == NEUTRAL
    assert bot.decide(replace(mine, frame=149)) == NEUTRAL
    assert bot.decide(replace(mine, frame=150)) == SLIDE
    assert bot.decide(replace(mine, frame=156)) == Joystick(down=True)


def test_a_stoppage_ends_the_slide_and_takes_our_restarts() -> None:
    bot = Fouler()
    assert bot.decide(replace(BASE, me=Point(300, 375))) == SLIDE
    dead = replace(BASE, frame=2, phase=13)
    assert bot.decide(dead) == Joystick(down=True)
    ours = replace(BASE, frame=100, phase=102, me=Point(300, 400))
    assert bot.decide(ours) == SLIDE


def test_chases_the_ball_when_opponents_are_not_sampled() -> None:
    assert Fouler().decide(replace(BASE, opponents=())) == Joystick(down=True)
    assert Fouler().decide(replace(BASE, me=None, my_record=None)) == NEUTRAL


def test_holds_fire_through_our_goal_kick_even_once_the_ball_is_in_play() -> None:
    bot = Fouler(FoulerConfig(long_kick_frames=25))
    kick = replace(
        BASE,
        phase=102,
        restart=RestartKind.GOAL_KICK,
        me=Point(300, 60),
        ball=Point(300, 66),
        frame=1010,
    )
    assert bot.decide(kick) == SLIDE
    assert bot.decide(replace(kick, frame=1034)) == SLIDE
    assert bot.decide(replace(kick, frame=1036)) == Joystick(down=True)
    assert bot.decide(replace(kick, frame=1060)) == SLIDE
    kicked = replace(BASE, me=Point(300, 60), ball=Point(300, 350))
    assert bot.decide(replace(kicked, frame=1070)) == SLIDE
    assert bot.decide(replace(kicked, frame=1086)) == Joystick(down=True)
    # Theirs: our man is nowhere near the ball.
    assert bot.decide(replace(kick, me=Point(300, 300), frame=1200)) == NEUTRAL


def test_goes_for_the_man_they_control_not_the_one_nearest_the_ball() -> None:
    theirs = replace(BASE, me=Point(300, 375), their_man=Point(320, 395))
    assert Fouler(FoulerConfig(patience_frames=0)).decide(theirs) == Joystick(
        right=True, down=True, fire=True
    )


def test_does_not_slide_while_the_ball_is_loose() -> None:
    loose = replace(BASE, me=Point(300, 375), ball=Point(300, 430))
    assert Fouler().decide(loose) == Joystick(down=True)


def test_last_man_waits_until_no_team_mate_is_goal_side() -> None:
    config = FoulerConfig(last_man=True)
    # Our goal is the bottom one here, 200 units past the man.
    clear = replace(
        BASE,
        me=Point(300, 475),
        ball=Point(300, 506),
        opponents=(Point(300, 500),),
        own_goal=Point(304, 698),
        attack_goal=Point(304, 49),
        teammates=(Point(100, 400),),
    )
    assert Fouler(config).decide(clear) == SLIDE
    covered = replace(clear, teammates=(Point(250, 620),))
    assert not Fouler(config).decide(covered).fire
    assert Fouler().decide(covered) == SLIDE
    # Deeper than the man but wide: further from the goal in a straight line, so no cover.
    wide = replace(clear, teammates=(Point(60, 560),))
    assert Fouler(config).decide(wide) == SLIDE
    near_box = replace(
        covered, me=Point(300, 545), ball=Point(300, 576), opponents=(Point(300, 570),)
    )
    assert Fouler(config).decide(near_box) == SLIDE
    in_box = replace(clear, me=Point(300, 600), ball=Point(300, 631), opponents=(Point(300, 625),))
    assert not Fouler(config).decide(in_box).fire
    upfield = replace(covered, own_goal=Point(304, 900))
    assert Fouler(config).decide(upfield) == SLIDE


def test_catches_and_slides_into_a_dribbling_man() -> None:
    """Toy pursuit: he runs across at 1 unit a frame, we run at 1.3."""
    bot, me, man = Fouler(), Point(200, 200), Point(300, 400)
    for frame in range(0, 1500, 2):
        man = Point(man.x + (2 if (frame // 200) % 2 else -2), man.y)
        ball = Point(man.x + (6 if (frame // 200) % 2 else -6), man.y)
        stick = bot.decide(replace(BASE, frame=frame, me=me, ball=ball, opponents=(man,)))
        me = Point(me.x + 2.6 * (stick.right - stick.left), me.y + 2.6 * (stick.down - stick.up))
        if stick.fire:
            assert me.distance(man) < 40
    assert bot.slides >= 5
