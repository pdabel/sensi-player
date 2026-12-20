from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

from sensi_player.bridge.client import Drained, Sample
from sensi_player.bridge.joystick import Joystick
from sensi_player.drills import kickoff_lob as kl

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


if "start_match" not in sys.modules:
    _load("start_match")
klo = _load("kickoff_lob")

READY = 77  # first frame after the restore at which fire kicks off
GEO = kl.Geometry(0xC1BEE2, 98)
BLOCK_A, BLOCK_B = 0xC0F7C2, 0xC0F83C


class FakeGame:
    """A kick-off that scores only when fire is followed by pulling back (down).

    Port 1 is team a, attacking up. Each drain returns the next 30 frames.
    """

    def __init__(self) -> None:
        self.staged: list[tuple[Joystick, int]] = []
        self.plan: list[Joystick] = []
        self.frame = 1000
        self.start: int | None = None
        self.score = 0
        self.warps = 0
        self.restores = 0

    def clear_stage(self) -> None:
        self.staged = []

    def stage(self, stick: Joystick, frames: int) -> int:
        self.staged.append((stick, frames))
        return len(self.staged)

    def load_state_staged(self, path: Path) -> int:
        self.plan = [s for s, n in self.staged for _ in range(n)]
        self.staged = []
        self.start = self.frame + 1
        self.score = 0
        self.restores += 1
        return len(self.plan)

    def started(self) -> int | None:
        return self.start

    def toggle_warp(self) -> None:
        self.warps += 1

    def release(self) -> None:
        pass

    def _values(self, rel: int) -> dict[str, int]:
        sticks = self.plan[: rel + 1]
        presses = [i for i, s in enumerate(sticks) if s.fire and i >= READY]
        phase, ball_y, sub = 102, 373, 0
        if presses:
            kick = presses[0]
            pulled = any(s.down for s in sticks[kick:])
            phase = 100
            ball_y = 373 - 3 * (rel - kick)
            if rel - kick > 100:
                phase = 101
                if pulled:
                    self.score = 1
                else:
                    sub = 3
        return {
            "match.phase": phase,
            "match.sub_state": sub,
            "match.ball_carrier_ptr": 0xC1BEE2 + 98 * 10,
            "match.team_in_possession_ptr": BLOCK_A,
            "score.team_a": self.score,
            "score.team_b": 0,
            "team_a.human_flag": 1,
            "team_b.human_flag": 0,
            "ball.x": 304,
            "ball.y": ball_y,
            "ball_shadow.x": 304,
            "ball_shadow.y": ball_y + 20,
            "player00.y": 690,
            "player11.y": 60,
            "input.fire_power_counter": 0,
        }

    def drain(self) -> Drained:
        rows = []
        for _ in range(30):
            self.frame += 1
            rel = self.frame - (self.start or self.frame)
            rows.append(Sample(self.frame, self._values(rel)))
        return Drained(rows, 0)


def setup(state: Path, lead_in: int = 0) -> object:
    return klo.Setup(state, GEO, "a", True, lead_in)


def test_finds_when_fire_is_first_accepted(tmp_path: Path) -> None:
    game = FakeGame()
    first = klo.look(game, tmp_path / "k.uss")
    assert kl.our_side(first) == "a" and kl.attacks_up(first, "a")
    assert klo.find_lead_in(game, setup(tmp_path / "k.uss"), pre_aim=3) == READY - 3 - (
        klo.PROBE_HOLD - 1
    )


def test_sweep_logs_goals_and_report_names_the_moves(tmp_path: Path) -> None:
    game = FakeGame()
    s = setup(tmp_path / "k.uss", READY)
    recipes = kl.grid(["F"], [2, 4], ["B", "F"], [0], [8])
    results: dict[str, tuple[kl.Recipe, kl.Outcome]] = {}
    out = klo.ResultsFile(tmp_path / "results.csv")
    goals = klo.sweep(game, s, recipes, results, out, tmp_path / "paths", None, "Sweep")
    late = [kl.Recipe("F", 2, "B", 0, 8, wait=5)]
    klo.sweep(game, s, late, results, out, tmp_path / "paths", None, "Late")
    out.close()
    assert goals == 2
    assert klo.load_results(tmp_path / "results.csv").keys() == results.keys()
    assert len(list((tmp_path / "paths").glob("*.csv"))) == 3
    # Resuming skips what is done.
    assert klo.sweep(game, s, recipes, results, out, tmp_path / "p2", None, "Again") == 0
    axes = {"hold": [2, 4], "delay": [0], "length": [8]}
    ranked = kl.rank(klo.grid_only(results), axes)
    klo.write_report(tmp_path / "r.md", s, ranked, results, [5])
    text = (tmp_path / "r.md").read_text()
    assert "2 goals in 4 tries" in text
    assert "Late start: 5: goal." in text
    assert "frames 3-4 (40 ms): up + fire" in text
    assert "frames 5-12 (160 ms): down" in text


class CpuKicksOff(FakeGame):
    """The other team kicks off; our kick-off line-up comes 200 frames in and stays."""

    def __init__(self) -> None:
        super().__init__()
        self.saved: list[Path] = []

    def _values(self, rel: int) -> dict[str, int]:
        v = super()._values(rel)
        v["match.team_in_possession_ptr"] = BLOCK_B if rel < 200 else BLOCK_A
        v["match.phase"] = 102 if rel < 20 or rel >= 200 else 100
        return v

    def snapshot(self) -> Sample:
        return Sample(self.frame, self._values(self.frame - (self.start or 0)))

    def save_state(self, path: Path) -> None:
        path.write_bytes(b"UAE")
        self.saved.append(path)


def test_makes_a_state_where_we_kick_off(tmp_path: Path) -> None:
    game = CpuKicksOff()
    state = tmp_path / "k.uss"
    first = klo.look(game, state)
    assert not kl.our_kick_off(first, BLOCK_A)
    out = klo.make_our_kick_off(game, state, tmp_path / "k_ours.uss", BLOCK_A)
    assert game.saved == [out] and out.read_bytes() == b"UAE"
