from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import sensi_player.train.snapshots as module
from sensi_player.train.learner import Learner
from sensi_player.train.progress_chart import likely_range, render, short, write_chart
from sensi_player.train.snapshots import (
    SECOND_TEST_SEED,
    Snapshot,
    Stopped,
    TestResult,
    chance_of_luck,
    is_due,
    read_snapshots,
    run_test,
    snapshot_path,
    take_snapshot,
)


def snap(number: int, decisions: int, goals: int, leap: bool = False) -> Snapshot:
    return Snapshot(number, decisions, 1.0, goals, 40, 9.5 if goals else None, leap=leap)


def test_when_a_snapshot_is_due() -> None:
    assert is_due(0, [])
    assert not is_due(49_999, [snap(0, 0, 0)]) and is_due(50_000, [snap(0, 0, 0)])
    late = [snap(9, 2_000_000, 0)]
    assert not is_due(2_100_000, late) and is_due(2_200_000, late)


def test_chance_of_luck() -> None:
    # Fisher's lady tasting tea: 3 of 4 right against 1 of 4 is 17 in 70.
    assert chance_of_luck(3, 4, 1, 4) == pytest.approx(17 / 70)
    assert chance_of_luck(0, 40, 0, 80) == 1
    assert chance_of_luck(20, 40, 5, 80) < 0.005


def test_a_test_is_the_same_every_time(
    small_learner: Learner, toy_envs: Callable[..., Any]
) -> None:
    results = [run_test(toy_envs(), small_learner.policy, 3, 7, lambda: False) for _ in range(2)]
    assert results[0] == results[1] and results[0].tries == 3


@pytest.fixture
def scripted(monkeypatch: pytest.MonkeyPatch) -> Callable[[dict[str, list[int]]], None]:
    """Goals each test will find, first and second tests apart."""

    def set_up(goals: dict[str, list[int]]) -> None:
        def fake(envs: Any, policy: Any, tries: int, seed: int, stop: Any) -> TestResult:
            which = "second" if seed == SECOND_TEST_SEED else "first"
            scored = goals[which].pop(0)
            return TestResult(scored, tries, scored * 100)

        monkeypatch.setattr(module, "run_test", fake)

    return set_up


def test_only_a_leap_that_happens_twice_is_marked(
    small_learner: Learner,
    scripted: Callable[[dict[str, list[int]]], None],
    tmp_path: Path,
) -> None:
    #        beginner, lucky, real, a bit better, another leap
    scripted({"first": [1, 12, 13, 17, 36], "second": [0, 2, 14, 35]})
    for i in range(5):
        small_learner.progress.decisions = i * 50_000
        take_snapshot(small_learner, None, tmp_path, lambda: False)  # type: ignore[arg-type]
    table = read_snapshots(tmp_path)
    assert [s.leap for s in table] == [False, False, True, False, True]
    assert [s.goals for s in table] == [1, 12, 13, 17, 36]  # the chart shows the same test for all
    assert [s.second_tries for s in table] == [40, 40, 40, 0, 40]
    assert table[2].goal_seconds == 8.0
    assert Learner.load(snapshot_path(tmp_path, 2)).progress.decisions == 100_000


def test_a_test_stopped_half_way_leaves_no_line(
    small_learner: Learner, toy_envs: Callable[..., Any], tmp_path: Path
) -> None:
    with pytest.raises(Stopped):
        take_snapshot(small_learner, toy_envs(), tmp_path, lambda: True)
    assert read_snapshots(tmp_path) == []


def test_chart(tmp_path: Path) -> None:
    assert "No snapshot" in write_chart(tmp_path).read_text()
    page = render("<b>", [snap(0, 0, 0), snap(1, 50_000, 30, leap=True)])
    assert "<b>" not in page and "&lt;b&gt;" in page
    assert "Leap: no. 1" in page and "30 of 40" in page and "http://" not in page
    assert render("x", [snap(0, 0, 0)])  # one point, at zero decisions
    low, high = likely_range(20, 40)
    assert (round(low, 2), round(high, 2)) == (0.35, 0.65)
    assert (short(0), short(150_000), short(2_500_000)) == ("0", "150k", "2.5M")
