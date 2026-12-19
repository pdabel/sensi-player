from __future__ import annotations

import importlib.util
import io
import sys
from pathlib import Path
from types import ModuleType

from sensi_player.bridge.client import Sample
from sensi_player.bridge.lua_shell import LuaShellError

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _load() -> ModuleType:
    # demo.py imports its sibling scripts the way `python scripts/demo.py` sees them.
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("demo_script", SCRIPTS / "demo.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["demo_script"] = module
    spec.loader.exec_module(module)
    return module


demo = _load()


def sample(
    a: int,
    b: int,
    flag_a: int = 1,
    flag_b: int = 0,
    minute: int | None = None,
    phase: int = 100,
) -> Sample:
    values = {
        "score.team_a": a,
        "score.team_b": b,
        "team_a.human_flag": flag_a,
        "team_b.human_flag": flag_b,
        "match.phase": phase,
    }
    if minute is not None:
        values["match.clock_tens"], values["match.clock_units"] = divmod(minute, 10)
    return Sample(0, values)


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class ScriptedClient:
    """Returns one sample per slice; each slice advances the clock by its length."""

    def __init__(self, samples: list[Sample | None], clock: Clock) -> None:
        self.samples = samples
        self.clock = clock
        self.slices = 0

    def play_slice(self, seconds: float) -> None:
        self.slices += 1
        self.clock.t += seconds

    def snapshot(self) -> Sample | None:
        return self.samples.pop(0) if len(self.samples) > 1 else self.samples[0]


def test_our_score_follows_the_human_team() -> None:
    assert demo.our_score(sample(2, 1)) == (2, 1)
    assert demo.our_score(sample(2, 1, flag_a=0, flag_b=1)) == (1, 2)
    assert demo.our_score(sample(0, 0, flag_a=0, flag_b=0)) is None


def test_announces_goals_and_returns_final_score() -> None:
    clock = Clock()
    client = ScriptedClient(
        [None, sample(0, 0), sample(1, 0), sample(1, 0), sample(1, 1), sample(1, 1)], clock
    )
    lines: list[str] = []
    score = demo.play_match(client, client.play_slice, 6, report=lines.append, clock=clock)
    assert score == (1, 1)
    assert lines == [
        "Ball chaser scores!  Ball chaser 1 - 0 opponent",
        "Opponent scores.  Ball chaser 1 - 1 opponent",
    ]
    assert client.slices == 6


def test_stops_when_the_emulator_goes_away() -> None:
    clock = Clock()
    client = ScriptedClient([sample(0, 0)], clock)
    alive = iter([True, True, False])
    score = demo.play_match(
        client, client.play_slice, None, is_alive=lambda: next(alive), clock=clock
    )
    assert score == (0, 0)
    assert client.slices == 2


def test_stops_when_the_shell_closes() -> None:
    clock = Clock()
    client = ScriptedClient([sample(3, 0)], clock)

    def broken(seconds: float) -> None:
        if clock.t >= 2:
            raise LuaShellError("connection closed")
        client.play_slice(seconds)

    assert demo.play_match(client, broken, None, clock=clock) == (3, 0)


def test_goals_carry_the_minute_and_half_and_full_time_are_called() -> None:
    clock = Clock()
    client = ScriptedClient(
        [
            sample(0, 0, minute=12),
            sample(1, 0, minute=13),
            sample(1, 0, minute=45, phase=101),
            sample(1, 0, minute=45, phase=101),
            sample(1, 0, minute=90, phase=100),
            sample(1, 0, minute=90, phase=100),
            sample(1, 0, minute=90, phase=101),
        ],
        clock,
    )
    lines: list[str] = []
    score = demo.play_match(client, client.play_slice, None, report=lines.append, clock=clock)
    assert score == (1, 0)
    assert lines == [
        "13'  Ball chaser scores!  Ball chaser 1 - 0 opponent",
        "45'  Half time.",
        "90'  Full time.",
    ]
    assert client.slices == 7


def test_keeps_playing_through_the_ninetieth_minute() -> None:
    clock = Clock()
    client = ScriptedClient([sample(0, 0, minute=90, phase=100)], clock)
    lines: list[str] = []
    demo.play_match(client, client.play_slice, 60, report=lines.append, clock=clock)
    assert lines == []
    assert client.slices == 60


def test_a_short_stoppage_after_ninety_is_not_full_time() -> None:
    clock = Clock()
    throw_in = [sample(0, 0, minute=90, phase=19)] * 3
    client = ScriptedClient([*throw_in, sample(0, 0, minute=90, phase=100)], clock)
    lines: list[str] = []
    demo.play_match(client, client.play_slice, 30, report=lines.append, clock=clock)
    assert lines == []


def test_full_time_when_play_stays_stopped_after_ninety() -> None:
    clock = Clock()
    client = ScriptedClient([sample(0, 0, minute=90, phase=0)], clock)
    lines: list[str] = []
    demo.play_match(client, client.play_slice, None, report=lines.append, clock=clock)
    assert lines == ["90'  Full time."]
    assert client.slices == 1 + int(demo.FULL_TIME_STOPPED_S / demo.CHUNK_S)


def test_change_log_writes_only_changes() -> None:
    out = io.StringIO()
    log = demo.ChangeLog(out)
    for s in [sample(0, 0, minute=89), sample(0, 0, minute=89), sample(0, 0, minute=90, phase=0)]:
        log(s)
    assert out.getvalue().splitlines() == ["frame,minute,phase", "0,89,100", "0,90,0"]
