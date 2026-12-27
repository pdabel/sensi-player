from __future__ import annotations

from pathlib import Path

import pytest

from sensi_player.bridge.states import state_path, wait_for_file


def test_bare_name_goes_in_the_states_folder(tmp_path: Path) -> None:
    assert state_path("kickoff", tmp_path) == (tmp_path / "kickoff.uss").resolve()
    assert state_path("kickoff.uss", tmp_path) == (tmp_path / "kickoff.uss").resolve()


def test_paths_are_made_absolute(tmp_path: Path) -> None:
    given = tmp_path / "pool" / "cpu_italy"
    assert state_path(str(given)) == (tmp_path / "pool" / "cpu_italy.uss").resolve()


@pytest.mark.parametrize("bad", ["kick off", "it's", 'a"b'])
def test_spaces_and_quotes_are_refused(tmp_path: Path, bad: str) -> None:
    with pytest.raises(ValueError):
        state_path(bad, tmp_path)


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def test_waits_until_the_size_settles(tmp_path: Path) -> None:
    path = tmp_path / "k.uss"
    clock = Clock()
    sizes = iter([b"", b"ab", b"abcd", b"abcd"])

    def sleep(s: float) -> None:
        clock.sleep(s)
        path.write_bytes(next(sizes, b"abcd"))

    assert wait_for_file(path, clock=clock, sleep=sleep) == 4


def test_times_out_when_nothing_is_written(tmp_path: Path) -> None:
    clock = Clock()
    with pytest.raises(TimeoutError):
        wait_for_file(tmp_path / "k.uss", timeout_s=1, clock=clock, sleep=clock.sleep)


def test_notices_the_emulator_exiting(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="exited"):
        wait_for_file(tmp_path / "k.uss", is_alive=lambda: False)


def test_a_link_is_not_followed(tmp_path: Path) -> None:
    """A fast copy is saved beside the state, so the target's folder must stay out of it."""
    (tmp_path / "real").mkdir()
    (tmp_path / "real" / "k.uss").write_text("")
    link = tmp_path / "k.uss"
    link.symlink_to(tmp_path / "real" / "k.uss")
    assert state_path(link) == link
