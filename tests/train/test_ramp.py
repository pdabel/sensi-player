from __future__ import annotations

from sensi_player.train.ramp import WINDOW, Ramp


def test_a_man_comes_on_once_half_of_the_last_tries_scored() -> None:
    ramp = Ramp(0)
    assert not any(ramp.add(0, scored=i % 2 == 0) for i in range(WINDOW - 1))
    assert ramp.add(0, scored=True) and ramp.opponents == 1
    assert not ramp.add(1, scored=True)  # the count starts again


def test_easier_tries_do_not_count() -> None:
    ramp = Ramp(3)
    assert not any(ramp.add(2, scored=True) for _ in range(3 * WINDOW))


def test_stays_with_too_few_goals_and_at_a_full_team() -> None:
    assert not any(Ramp(3).add(3, scored=i % 3 == 0) for i in range(3 * WINDOW))
    full = Ramp(11)
    assert not any(full.add(11, scored=True) for _ in range(3 * WINDOW))


def test_three_in_four_tries_have_the_current_number() -> None:
    assert Ramp(0).choices() == (0,)
    assert Ramp(1).choices() == (0, 1, 1, 1)
    assert Ramp(3).choices() == (0, 1, 2) + (3,) * 9
