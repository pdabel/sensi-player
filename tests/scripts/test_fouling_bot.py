from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from sensi_player.bots.fouler import Fouler
from sensi_player.bridge.client import Sample
from sensi_player.bridge.joystick import Joystick
from sensi_player.game.ram_map import MemoryRegion, load_ram_map

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
RAM = load_ram_map()
BASE = RAM.player_base or 0


def _load() -> ModuleType:
    # It imports its sibling scripts the way `python scripts/fouling_bot.py` sees them.
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("fouling_bot", SCRIPTS / "fouling_bot.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["fouling_bot"] = module
    spec.loader.exec_module(module)
    return module


fb = _load()


def sample(frame: int, phase: int, minute: int = 27, taker: str = "b") -> Sample:
    """We are team A, our #5 beside their man, who has the ball."""
    v = dict.fromkeys((e.name for e in fb.watch_entries(RAM)), 0)
    v.update({f"player{k:02d}.number": k % 11 + 1 for k in range(22)})
    v.update(
        {
            "match.phase": phase,
            "match.clock_tens": minute // 10,
            "match.clock_units": minute % 10,
            "match.team_in_possession_ptr": 0xA0 if taker == "a" else 0xB0,
            "team_a.opposing_team_ptr": 0xB0,
            "team_b.opposing_team_ptr": 0xA0,
            "team_a.human_flag": 1,
            "team_a.controlled_player_ptr": BASE + 4 * 98,
            "team_a.ctrl_number": 5,
            "team_a.ctrl_x": 300,
            "team_a.ctrl_y": 375,
            "player12.x": 300,
            "player12.y": 400,
            "ball.x": 300,
            "ball.y": 406,
        }
    )
    return Sample(frame, v)


class FakeClient:
    def __init__(self, samples: list[Sample] | None = None, saves: bool = True) -> None:
        self.samples = samples or []
        self.saves = saves
        self.events: list[str] = []
        self.sticks: list[Joystick] = []

    def dump(self, path: Path, start: int, length: int) -> Path:
        self.events.append(path.name)
        return path

    def save_state(self, path: Path) -> None:
        self.events.append(path.name)
        if self.saves:
            path.write_bytes(b"x")

    def snapshot(self) -> Sample | None:
        return self.samples.pop(0) if self.samples else None

    def set_joystick(self, stick: Joystick) -> None:
        self.sticks.append(stick)


def recorder(client: FakeClient, folder: Path, lines: list[str]) -> fb.FoulRecorder:
    return fb.FoulRecorder(
        client, folder, [MemoryRegion("slow", 0, 2)], BASE + 11 * 98, lines.append
    )


def rows(folder: Path) -> list[dict[str, str]]:
    with (folder / "fouls.csv").open(newline="") as f:
        return list(csv.DictReader(f))


def test_watch_list_has_every_player_once() -> None:
    names = [e.name for e in fb.watch_entries(RAM)]
    assert len(names) == len(set(names))
    assert {"player21.x", "team_a.ctrl_number", "match.restart_code", "ball.x"} <= set(names)


def test_records_state_before_ram_then_ram_at_the_free_kick(tmp_path: Path) -> None:
    client, lines = FakeClient(), []
    rec = recorder(client, tmp_path, lines)
    rec.start_match(sample(1, 102))
    for frame, phase in [(2, 100), (3, 101), (4, 13), (5, 13), (6, 102), (7, 102), (8, 100)]:
        rec(sample(frame, phase), "a")
    rec.close()
    assert client.events == [
        "f0000001_start.slow.bin",
        "foul001.uss",
        "f0000004_stop.slow.bin",
        "f0000006_ready.slow.bin",
    ]
    (row,) = rows(tmp_path)
    assert (row["foul"], row["match"], row["minute"], row["code"]) == ("1", "1", "27", "13")
    assert (row["free_kick_to"], row["our_player"]) == ("them", "5")
    assert (row["stop_dump"], row["ready_dump"]) == ("f0000004_stop", "f0000006_ready")
    assert lines == ["Foul 1: match 1, 27', we fouled them (free kick)"]
    assert rec.missing_states() == []


def test_names_the_booked_player_once_and_resets_between_matches(tmp_path: Path) -> None:
    lines: list[str] = []
    rec = recorder(FakeClient(), tmp_path, lines)
    cards: dict[str, int] = {}

    def play(frame: int, phase: int) -> None:
        s = sample(frame, phase)
        s.values.update(cards)
        if phase != 100:
            s.values["team_a.controlled_player_ptr"] = 0  # as in the game's stoppages
        rec(s, "a")

    rec.start_match(sample(0, 102))
    play(1, 100)
    cards = {"player02.cards": 1}
    for n, phase in enumerate([13, 102, 100, 13, 102, 100]):
        play(2 + n, phase)
    cards = {"player02.cards": -1, "player21.cards": 1}
    for n, phase in enumerate([13, 102]):
        play(10 + n, phase)
    rec.start_match(sample(20, 102))
    cards = {"player05.cards": 1}  # booked before the save state was made
    play(21, 100)
    cards["player02.cards"] = 1
    for n, phase in enumerate([7, 102]):
        play(22 + n, phase)
    rec.close()
    assert [r["card"] for r in rows(tmp_path)] == [
        "our #3: 0->1",
        "",
        "our #3: 1->-1; their #11: 0->1",
        "our #3: 0->1",
    ]
    assert lines[0].endswith("(free kick)  YELLOW: our #3: 0->1")
    assert "  RED: our #3: 1->-1" in lines[2]


def test_ignores_throw_ins_but_keeps_unknown_codes(tmp_path: Path) -> None:
    client = FakeClient(saves=False)
    rec = recorder(client, tmp_path, [])
    for frame, phase in enumerate([100, 16, 102, 100, 1, 102, 100, 99]):
        rec(sample(frame, phase, taker="a"), "a")
    rec.close()  # stopped before the free kick: the foul is still written
    (row,) = rows(tmp_path)
    assert (row["code"], row["ready_dump"], row["free_kick_to"]) == ("99", "", "")
    assert rec.missing_states() == ["foul001.uss"]


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def test_plays_until_full_time_and_tells_the_recorder() -> None:
    samples = [sample(1, 100), sample(1, 100), sample(8, 13)]
    samples += [sample(10 + n, 101, minute=90) for n in range(40)]
    client, clock, seen = FakeClient(samples), Clock(), []
    done = fb.play_match(
        client,
        Fouler(),
        lambda s, side: seen.append((s.frame, side)),
        RAM,
        clock=clock,
        sleep=clock.sleep,
    )
    assert done and seen[:2] == [(1, "a"), (8, "a")]
    assert client.sticks[0] == Joystick(down=True, fire=True)
    assert 0 < len(client.samples) < 20  # about a second of 101 after 90'


def test_stops_when_the_emulator_goes_away() -> None:
    alive = iter([True, True, False])
    client, clock = FakeClient([sample(1, 100)]), Clock()
    assert not fb.play_match(
        client, Fouler(), lambda s, side: None, RAM, lambda: next(alive), clock, clock.sleep
    )


def test_full_time_needs_play_to_stay_stopped_after_ninety() -> None:
    clock = Clock()
    over = fb.FullTime(clock)
    assert not over(sample(1, 101, minute=45).values)
    assert not over(sample(1, 13, minute=90).values)
    clock.t = 5
    assert not over(sample(1, 13, minute=90).values)
    assert not over(sample(1, 100, minute=90).values)
    assert not over(sample(1, 13, minute=90).values)
    clock.t = 15  # a card at 90' keeps play stopped for up to 10 s
    assert not over(sample(1, 13, minute=90).values)
    clock.t = 20
    assert over(sample(1, 13, minute=90).values)


def test_needs_the_save_state(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="save_state"):
        fb.main(["--state", str(tmp_path / "none.uss")])


class PokeRecorder:
    def __init__(self) -> None:
        self.words: list[dict[int, int]] = []

    def write_words(self, words: dict[int, int]) -> None:
        self.words.append(words)


def breakaway(frame: int, man_y: int = 250) -> Sample:
    """Our keeper is at the top goal; their #2 has the ball ``man_y`` down the pitch."""
    s = sample(frame, 100)
    s.values.update({f"player{k:02d}.y": 200 for k in range(1, 11)})
    s.values.update(
        {
            "goal_top.y": 49,
            "goal_bottom.y": 698,
            "player00.y": 60,
            "team_a.ctrl_y": man_y + 40,
            "team_b.controlled_player_ptr": BASE + 12 * 98,
            "team_b.ctrl_x": 300,
            "team_b.ctrl_y": man_y,
            "ball.y": man_y - 6,
            "player02.cards": -1,
            "player03.y": 600,
        }
    )
    return s


def test_decides_only_on_a_state_from_after_the_move() -> None:
    client, clock = FakeClient([breakaway(1), breakaway(2)]), Clock()
    alive = iter([True, True, True, False])
    staged = iter([True, False])
    fb.play_match(
        client,
        Fouler(),
        lambda s, side: None,
        RAM,
        lambda: next(alive),
        clock,
        clock.sleep,
        stage=lambda state, values: next(staged),
    )
    assert len(client.sticks) == 1


def test_stages_a_counter_attack_by_moving_the_covering_players() -> None:
    client, lines = PokeRecorder(), []
    stage = fb.CounterAttack(client, RAM, lines.append)

    def step(s: Sample) -> None:
        stage(fb.build_state(s.frame, s.values, "a", BASE, 98), s.values)

    step(breakaway(1, man_y=120))  # too near the area
    step(breakaway(2, man_y=450))  # too far out
    assert client.words == []
    step(breakaway(3))
    # Not the keeper, the bot's own man (4), the one sent off (2) or the one upfield (3).
    moved = [RAM.get(f"player{k:02d}.y").addr for k in (1, 5, 6, 7, 8, 9, 10)]
    assert client.words[0] == {
        **dict.fromkeys(moved, 499),
        # The bot's man: straight behind theirs, who runs at the top goal.
        RAM.get("player04.x").addr: 300,
        RAM.get("player04.y").addr: 272,
    }
    step(breakaway(400))
    assert len(client.words) == 1
    step(breakaway(503))
    assert len(client.words) == 2
    assert lines[0] == "Counter-attack 1: moved 7 of our players upfield"


def test_traces_what_follows_a_staged_counter_attack(tmp_path: Path) -> None:
    trace = fb.StageTrace(tmp_path / "staged.csv", frames=10)

    def step(frame: int) -> None:
        s = breakaway(frame)
        trace(fb.build_state(frame, s.values, "a", BASE, 98), Joystick(up=True, fire=True))

    step(1)  # nothing staged yet
    trace.start(1, 3)
    step(5)
    step(14)
    trace.close()
    with (tmp_path / "staged.csv").open(newline="") as f:
        (row,) = csv.DictReader(f)
    assert (row["counter_attack"], row["frame"], row["gap"]) == ("1", "5", "40.0")
    assert row["stick"] == "up+fire"
