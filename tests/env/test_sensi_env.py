from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

import numpy as np
import pytest
from gymnasium.utils.env_checker import check_env

from sensi_player.bridge.client import Sample
from sensi_player.bridge.joystick import NEUTRAL, Joystick
from sensi_player.bridge.stepper import StepperError
from sensi_player.env.actions import action_index
from sensi_player.env.sensi_env import START_ATTEMPTS, EnvConfig, SensiEnv
from sensi_player.game.ram_map import load_ram_map

Rows = Callable[..., dict[str, int]]
STATE = Path("states/kickoff.uss")


class FakeStepper:
    """A match where nothing happens except what ``script`` changes at each step."""

    def __init__(self, row: dict[str, int], script: list[dict[str, int]] | None = None) -> None:
        self.start = row
        self.script = script or []
        self.row = dict(row)
        self.frame = 0
        self.steps = 0
        self.sticks: list[tuple[Joystick, int]] = []
        self.loads: list[Path] = []
        self.closed = False

    def step(self, stick: Joystick, frames: int) -> Sample:
        self.sticks.append((stick, frames))
        self.frame += frames
        if self.steps < len(self.script):
            self.row.update(self.script[self.steps])
        self.steps += 1
        # The ball follows the stick, so different actions look different.
        self.row["ball.x"] += int(stick.right) - int(stick.left)
        return Sample(self.frame, dict(self.row))

    def load_state(self, path: Path) -> Sample:
        self.loads.append(path)
        self.row, self.steps = dict(self.start), 0
        self.frame += 2
        return Sample(self.frame, dict(self.row))

    def save_state(self, path: Path) -> None:
        raise AssertionError("not asked for")

    def write_words(self, words: Mapping[int, int]) -> None:
        raise AssertionError("a match must not be tampered with")

    def is_running(self) -> bool:
        return True

    def close(self) -> None:
        self.closed = True


def make(stepper: FakeStepper, config: EnvConfig | None = None) -> SensiEnv:
    return SensiEnv(lambda: stepper, [STATE], load_ram_map(), config or EnvConfig(jitter_frames=0))


def test_passes_gymnasiums_checker(match_row: Rows) -> None:
    stepper = FakeStepper(match_row("open_play_second_half"))
    check_env(make(stepper, EnvConfig(jitter_frames=5)), skip_render_check=True)


def test_emulator_starts_at_the_first_reset_only(match_row: Rows) -> None:
    starts: list[int] = []
    stepper = FakeStepper(match_row())

    def start() -> FakeStepper:
        starts.append(1)
        return stepper

    env = SensiEnv(start, [STATE], load_ram_map())
    assert starts == []
    env.reset(seed=1)
    env.reset()
    # The first start restores once more, to see that the game is running.
    assert starts == [1] and stepper.loads == [STATE, STATE, STATE]
    env.close()
    assert stepper.closed


def test_step_holds_the_stick_for_four_frames(match_row: Rows) -> None:
    stepper = FakeStepper(match_row("open_play_second_half"))
    env = make(stepper)
    env.reset(seed=0)
    env.step(np.int64(action_index(0, 1, fire=True)))
    assert stepper.sticks == [(Joystick(down=True, fire=True), 4)]


def test_jitter_waits_with_the_stick_let_go(match_row: Rows) -> None:
    stepper = FakeStepper(match_row())
    _, info = make(stepper, EnvConfig(jitter_frames=50)).reset(seed=3)
    assert stepper.sticks == [(NEUTRAL, info["idle_frames"])]


def test_goal_ends_the_episode(match_row: Rows) -> None:
    row = match_row("open_play_second_half")
    stepper = FakeStepper(row, [{}, {"score.team_a": row["score.team_a"] + 1}])
    env = make(stepper)
    env.reset(seed=0)
    assert env.step(np.int64(0))[2] is False
    _, reward, terminated, _, info = env.step(np.int64(0))
    assert terminated and reward == pytest.approx(10) and info["rewards"] == {"goal": 10}


def test_half_time_ends_the_episode_but_a_stoppage_does_not(match_row: Rows) -> None:
    half = {"match.clock_tens": 4, "match.clock_units": 5, "match.phase": 101}
    env = make(FakeStepper(match_row("open_play_second_half"), [half]))
    env.reset(seed=0)
    assert [env.step(np.int64(0))[2] for _ in range(3)] == [False, False, True]
    early = {"match.phase": 101, "match.clock_tens": 3}
    env = make(FakeStepper(match_row("open_play_second_half"), [early]))
    env.reset(seed=0)
    assert not any(env.step(np.int64(0))[2] for _ in range(5))


def test_step_limit_truncates(match_row: Rows) -> None:
    env = make(FakeStepper(match_row()), EnvConfig(max_steps=2, jitter_frames=0))
    env.reset(seed=0)
    assert env.step(np.int64(0))[3] is False
    assert env.step(np.int64(0))[2:4] == (False, True)


def test_step_before_reset(match_row: Rows) -> None:
    with pytest.raises(RuntimeError, match="reset"):
        make(FakeStepper(match_row())).step(np.int64(0))


class DyingStepper(FakeStepper):
    def step(self, stick: Joystick, frames: int) -> Sample:
        raise StepperError("FS-UAE exited with code -11")


def test_a_failed_start_is_tried_again(match_row: Rows) -> None:
    starts: list[int] = []

    def start() -> FakeStepper:
        starts.append(1)
        if len(starts) < 3:
            raise StepperError("FS-UAE exited with code -10")
        return FakeStepper(match_row())

    SensiEnv(start, [STATE], load_ram_map()).reset(seed=0)
    assert len(starts) == 3


def test_gives_up_when_it_never_starts() -> None:
    starts: list[int] = []

    def start() -> FakeStepper:
        starts.append(1)
        raise StepperError("no")

    with pytest.raises(StepperError):
        SensiEnv(start, [STATE], load_ram_map()).reset(seed=0)
    assert len(starts) == START_ATTEMPTS


def test_an_emulator_lost_mid_match_ends_the_episode_only(match_row: Rows) -> None:
    dying, healthy = DyingStepper(match_row()), FakeStepper(match_row())
    steppers = iter([dying, healthy])
    env = SensiEnv(lambda: next(steppers), [STATE], load_ram_map(), EnvConfig(jitter_frames=0))
    env.reset(seed=0)
    obs, reward, terminated, truncated, info = env.step(np.int64(0))
    assert env.observation_space.contains(obs)
    assert (reward, terminated, truncated) == (0.0, False, True) and "emulator_lost" in info
    assert dying.closed
    env.reset()
    assert env.step(np.int64(0))[3] is False


def test_a_frozen_game_is_not_played(match_row: Rows) -> None:
    class Frozen(FakeStepper):
        def is_running(self) -> bool:
            return False

    env = SensiEnv(lambda: Frozen(match_row()), [STATE], load_ram_map())
    with pytest.raises(StepperError, match="frozen"):
        env.reset(seed=0)


WHOLE = EnvConfig(jitter_frames=0, whole_match=True, end_on_goal=False, skip_stoppages=True)


def test_a_stoppage_is_skipped_but_not_the_restart(match_row: Rows) -> None:
    corner = [{"match.phase": 101}, {"match.phase": 4}, {}, {}, {"match.phase": 102}]
    stepper = FakeStepper(match_row("open_play_second_half"), corner)
    env = make(stepper, EnvConfig(jitter_frames=0, skip_stoppages=True))
    env.reset(seed=0)
    env.step(np.int64(0))
    env.step(np.int64(1))
    assert env.view is not None and env.view.phase == 102
    assert [frames for _, frames in stepper.sticks] == [4, 4, 10, 10, 10]
    assert all(stick == NEUTRAL for stick, _ in stepper.sticks[2:])


def test_a_try_ends_when_play_never_resumes(match_row: Rows) -> None:
    stepper = FakeStepper(match_row("open_play_second_half"), [{"match.phase": 13}])
    env = make(stepper, EnvConfig(jitter_frames=0, skip_stoppages=True))
    env.reset(seed=0)
    *_, ended, cut, info = env.step(np.int64(0))
    assert not ended and cut and info["outcome"] == "stuck"


def test_presses_fire_when_a_restart_hangs(match_row: Rows) -> None:
    ready_then_not = [{"match.phase": 102}, {"match.phase": 13}]
    stepper = FakeStepper(match_row("open_play_second_half"), ready_then_not)
    env = make(stepper, EnvConfig(jitter_frames=0, skip_stoppages=True))
    env.reset(seed=0)
    env.step(np.int64(0))
    env.step(np.int64(0))
    fire = [stick.fire for stick, _ in stepper.sticks[2:]]
    assert fire[:9] == [False] * 5 + [False, True, False, True]


def test_a_start_with_a_man_far_off_the_pitch_is_no_good(match_row: Rows) -> None:
    row = match_row("open_play_second_half")
    for x, good in ((row["player03.x"], True), (1313, False)):
        env = make(FakeStepper({**row, "player03.x": x}))
        env.reset(seed=0)
        assert env.is_good_start(STATE) is good


def test_a_whole_match_goes_on_through_half_time(match_row: Rows) -> None:
    row = match_row("open_play_second_half", **{"match.clock_tens": 4, "match.clock_units": 5})
    nobody = {"team_a.human_flag": 0, "match.phase": 101}
    swapped = {"team_b.human_flag": 1, "match.phase": 102}
    env = make(FakeStepper(row, [{"match.phase": 101}, {}, {}, {}, nobody, swapped]), WHOLE)
    env.reset(seed=0)
    assert not any(env.step(np.int64(0))[2] for _ in range(6))
    assert env.view is not None and env.view.side == "b"


@pytest.mark.parametrize(("goals", "outcome"), [(1, "defeat"), (7, "draw"), (8, "win")])
def test_a_whole_match_ends_at_the_whistle(match_row: Rows, goals: int, outcome: str) -> None:
    row = match_row("open_play_second_half", **{"match.clock_tens": 9, "match.clock_units": 0})
    # The bot's club is the first in the table, so score.team_a; the other has 7.
    script = [{}, {"score.team_a": goals}, {"match.phase": 101}]
    env = make(FakeStepper(row, script), WHOLE)
    env.reset(seed=0)
    steps = 0
    while True:
        _, _, ended, cut, info = env.step(np.int64(0))
        steps += 1
        if ended or cut:
            break
    assert info["outcome"] == outcome and (info["score_us"], info["score_them"]) == (goals, 7)
    assert steps == 3 + 13  # 50 frames after play stopped, 4 at a time
