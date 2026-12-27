"""Let a bot foul everyone and record every foul and card, to find red cards in RAM.

    python scripts/fouling_bot.py --fs-uae ~/fs-uae/fs-uae

FS-UAE boots, the bot starts from states/kickoff.uss (make it with
save_state.py) and slides into the other team until full time, then starts
again until ``--matches`` are played. Keep your hands off the joystick.
``--attach`` uses an FS-UAE that is already open; the save state still
replaces whatever it is showing. Ctrl-C stops early and keeps what was recorded.

Every foul gets a number and, in runs/fouls/<session>/:

- a line in fouls.csv: match, minute, who gets the free kick, and any card, as
  the booked player's number and his card value before and after (0 none,
  1 yellow, -1 sent off);
- RAM dumps as play stops and when the free kick is ready;
- foulNNN.uss, a save state from the moment play stopped. To watch foul 7 again:

    python scripts/start_match.py --fs-uae ~/fs-uae/fs-uae --no-kick-off \\
        --jitter 0 --state runs/fouls/<session>/foul007.uss

About 2 MB per foul plus the save state. They hold the game's code, so they
stay in runs/.

``--stage`` sets up counter-attacks for a straight red (decision 0007): when an
attacker has the ball in our half, it moves our other defenders upfield in RAM,
and the bot's own man right behind the attacker, so he is the last man. Those
matches are for testing the referee only.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import math
import os
import random
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Protocol

import ball_chaser as bc
import demo
import restart_log as rl
import start_match as sm

from sensi_player.bots.ball_chaser import stick_towards
from sensi_player.bots.fouler import Fouler, FoulerConfig
from sensi_player.bridge.client import BridgeClient, Sample
from sensi_player.bridge.joystick import NEUTRAL, Joystick
from sensi_player.bridge.launcher import REPO_ROOT
from sensi_player.bridge.lua_shell import DEFAULT_HOST, DEFAULT_PORT, LuaShell, LuaShellError
from sensi_player.bridge.states import state_path
from sensi_player.bridge.watch import WatchEntry, write_watch
from sensi_player.game.clock import game_minute
from sensi_player.game.ram_map import MemoryRegion, RamMap, load_ram_map
from sensi_player.game.restarts import (
    PLAY_PHASE,
    READY_PHASE,
    STOPPING_PHASE,
    RestartKind,
    restart_kind,
    restart_side,
)
from sensi_player.game.state import PLAYERS_PER_TEAM, SENT_OFF, GameState, Point, build_state

# Unknown codes count too: a sending-off may turn out to have its own.
FOUL_KINDS = (RestartKind.FREE_KICK, RestartKind.PENALTY, RestartKind.UNKNOWN)
COLUMNS = [
    "foul",
    "match",
    "frame",
    "minute",
    "code",
    "free_kick_to",
    "our_player",
    "card",
    "x",
    "y",
    "stop_dump",
    "ready_dump",
    "state",
]


class FoulClient(rl.Dumper, Protocol):
    def save_state(self, path: Path) -> None: ...


class PokeClient(Protocol):
    def write_words(self, words: Mapping[int, int]) -> None: ...


class PlayClient(Protocol):
    def snapshot(self) -> Sample | None: ...

    def set_joystick(self, stick: Joystick) -> None: ...


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument(
        "--fs-uae",
        type=Path,
        default=Path(os.environ.get("SENSI_FS_UAE", "fs-uae")),
        help="Lua-patched fs-uae binary (default: $SENSI_FS_UAE, else fs-uae on PATH)",
    )
    p.add_argument("--attach", action="store_true", help="use an FS-UAE that is already open")
    p.add_argument("--state", default="kickoff", help="save state each match starts from")
    p.add_argument("--matches", type=int, default=3)
    p.add_argument("--slide-range", type=float, default=FoulerConfig.slide_range)
    p.add_argument(
        "--style",
        choices=("last-man", "anywhere"),
        default="last-man",
        help="last-man: near our goal foul only as the last defender, for a red card",
    )
    p.add_argument(
        "--stage",
        action="store_true",
        help="move our defenders upfield when an attacker breaks, to force a straight red",
    )
    p.add_argument("--config", type=Path, default=REPO_ROOT / "configs" / "sensi.fs-uae")
    p.add_argument("--ram-map", type=Path, default=REPO_ROOT / "configs" / "ram_map.yaml")
    p.add_argument("--timeout", type=float, default=300.0, help="seconds to wait for kick-off")
    p.add_argument("--session", default=datetime.now().strftime("%Y%m%d-%H%M%S"))
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    return p.parse_args(argv)


def watch_entries(ram_map: RamMap) -> list[WatchEntry]:
    """What the ball chaser and restart log read, plus every player's position."""
    chosen = {e.name: e for e in [*bc.watch_entries(ram_map), *rl.watch_entries(ram_map)]}
    for f in ram_map.fields:
        if f.name.startswith("player"):
            chosen[f.name] = WatchEntry(f.name, f.addr, f.type, f.ptr)
    return list(chosen.values())


class FoulRecorder:
    """Saves the state and RAM as a foul stops play, and RAM again at the free kick.

    The game books the player on the foul itself, so to find a card compare
    with the ready dump of the foul before. ``other_half_ptr`` is the first
    record of the second team in the player table; it tells our men from theirs.
    """

    def __init__(
        self,
        client: FoulClient,
        folder: Path,
        regions: Sequence[MemoryRegion],
        other_half_ptr: int,
        report: Callable[[str], None] = print,
    ) -> None:
        self.client = client
        self.folder = folder
        self.other_half_ptr = other_half_ptr
        self.report = report
        self.match = 0
        self.count = 0
        self._dumps = rl.StoppageDumps(client, folder, regions)
        self._file = (folder / "fouls.csv").open("w", newline="")
        self._writer = csv.writer(self._file)
        self._writer.writerow(COLUMNS)
        self._last_phase: int | None = None
        self._our_player: int | None = None
        self._ours_second: bool | None = None  # are we the second half of the player table?
        self._cards: dict[str, int] = {}  # by "our #3" / "their #11", now
        # The same when the last foul was written; None until the match is first seen in
        # play, because a save state from mid-match starts with cards already given.
        self._cards_before: dict[str, int] | None = None
        self._open: dict[str, object] | None = None  # the foul whose free kick is not ready yet

    def start_match(self, sample: Sample) -> None:
        """Dump RAM before any foul, when nobody can have a card."""
        self._write_open()
        self.match += 1
        self._last_phase = None
        self._cards = {}
        self._cards_before = None
        self._dumps("start", sample.frame, sample.values)

    def __call__(self, sample: Sample, side: str) -> None:
        values = sample.values
        phase = values["match.phase"]
        self._cards = self._read_cards(values, side) or self._cards
        if self._cards_before is None and self._cards:
            self._cards_before = self._cards
        if phase == PLAY_PHASE:
            self._write_open()
            self._our_player = values.get(f"team_{side}.ctrl_number")
        moment = rl.dump_moment(self._last_phase, phase)
        self._last_phase = phase
        if moment == "stop" and restart_kind(phase) in FOUL_KINDS:
            self._stop(sample, phase)
        elif moment == "ready" and self._open is not None:
            self._ready(sample, side)

    def _read_cards(self, values: Mapping[str, int], side: str) -> dict[str, int]:
        ctrl = values[f"team_{side}.controlled_player_ptr"]
        if ctrl != 0:  # it is null through most stoppages, just when cards are given
            self._ours_second = ctrl >= self.other_half_ptr
        if self._ours_second is None:
            return {}
        cards = {}
        for k in range(2 * PLAYERS_PER_TEAM):
            ours = (k >= PLAYERS_PER_TEAM) == self._ours_second
            who = f"{'our' if ours else 'their'} #{values[f'player{k:02d}.number']}"
            cards[who] = values[f"player{k:02d}.cards"]
        return cards

    def _stop(self, sample: Sample, code: int) -> None:
        self._write_open()
        self.count += 1
        state = state_path(self.folder / f"foul{self.count:03d}")
        self.client.save_state(state)
        label = self._dumps("stop", sample.frame, sample.values)
        minute = game_minute(sample.values)
        self._open = {
            "foul": self.count,
            "match": self.match,
            "frame": sample.frame,
            "minute": "" if minute is None else minute,
            "code": code,
            "free_kick_to": "",
            "our_player": "" if self._our_player is None else self._our_player,
            "card": "",
            "x": sample.values["ball.x"],
            "y": sample.values["ball.y"],
            "stop_dump": label,
            "ready_dump": "",
            "state": state.name,
        }

    def _ready(self, sample: Sample, side: str) -> None:
        assert self._open is not None
        taker = restart_side(sample.values)
        self._open["ready_dump"] = self._dumps("ready", sample.frame, sample.values)
        if taker is not None:
            self._open["free_kick_to"] = "us" if taker == side else "them"
        self._write_open()

    def _write_open(self) -> None:
        row, self._open = self._open, None
        if row is None:
            return
        before = self._cards_before or {}
        row["card"] = "; ".join(
            f"{who}: {before.get(who, 0)}->{now}"
            for who, now in self._cards.items()
            if now != before.get(who, 0)
        )
        self._cards_before = self._cards
        self._writer.writerow([row[c] for c in COLUMNS])
        self._file.flush()
        self.report(describe(row))

    def missing_states(self) -> list[str]:
        names = [f"foul{n:03d}.uss" for n in range(1, self.count + 1)]
        return [n for n in names if not (self.folder / n).is_file()]

    def close(self) -> None:
        self._write_open()
        self._dumps.close()
        self._file.close()


def describe(row: Mapping[str, object]) -> str:
    who = {
        "them": "we fouled them",
        "us": "they fouled us",
        "": "free kick side unknown",
    }[str(row["free_kick_to"])]
    kind = restart_kind(int(str(row["code"]))).value
    card = card_text(str(row["card"]))
    return f"Foul {row['foul']}: match {row['match']}, {row['minute']}', {who} ({kind}){card}"


def card_text(card: str) -> str:
    """The card column in words. Any change but 0 to 1 is taken for a red.

    0->-1 would be a straight red, which had not been seen when this was written.
    """
    if not card:
        return ""
    yellow = all(change.endswith(": 0->1") for change in card.split("; "))
    return f"  {'YELLOW' if yellow else 'RED'}: {card}"


class CounterAttack:
    """Leaves the bot as last man, right behind the attacker, by moving our players in RAM.

    Paul sees straight reds after a counter-attack with the defenders still up
    the pitch. The bot rarely gets caught like that by itself. In the first
    staged run the attackers shot before the last man got to them (Paul), so
    he is put within reach of a slide, on the far side of the man from the ball.
    """

    MIN_DEPTH = 180.0  # pitch units from our goal line; nearer, he shoots or reaches the area
    MAX_DEPTH = 320.0
    BEHIND = 22.0  # inside the bot's slide range, outside the 6 units where a slide hits
    UPFIELD = 450.0  # where our players go, from our goal line: the other half
    REPEAT_FRAMES = 500

    def __init__(
        self,
        client: PokeClient,
        ram_map: RamMap,
        report: Callable[[str], None] = print,
        trace: StageTrace | None = None,
    ) -> None:
        self.client = client
        self.ram_map = ram_map
        self.report = report
        self.trace = trace
        self.count = 0
        self._last_frame: int | None = None

    def __call__(self, state: GameState, values: Mapping[str, int]) -> bool:
        """Set one up if the moment is right; True if players were moved."""
        man, me, goal = state.their_man, state.me, state.own_goal
        if not state.in_play or man is None or me is None or state.my_record is None:
            return False
        if self._last_frame is not None and state.frame - self._last_frame < self.REPEAT_FRAMES:
            return False
        has_ball = man.distance(state.ball) <= FoulerConfig.foul_radius
        depth = abs(man.y - goal.y)
        if not (has_ball and self.MIN_DEPTH <= depth <= self.MAX_DEPTH):
            return False
        y = goal.y + (self.UPFIELD if man.y > goal.y else -self.UPFIELD)
        keeper = state.my_record - state.my_record % PLAYERS_PER_TEAM
        words = {}
        for k in range(keeper + 1, keeper + PLAYERS_PER_TEAM):
            name = f"player{k:02d}"
            covers = abs(values[f"{name}.y"] - goal.y) < self.UPFIELD
            if k != state.my_record and covers and values[f"{name}.cards"] != SENT_OFF:
                words[self.ram_map.get(f"{name}.y").addr] = round(y)
        spot = self._spot_behind(man, state.ball, goal)
        for axis, value in (("x", spot.x), ("y", spot.y)):
            words[self.ram_map.get(f"player{state.my_record:02d}.{axis}").addr] = round(value)
        self._last_frame = state.frame
        self.client.write_words(words)
        self.count += 1
        if self.trace is not None:
            self.trace.start(self.count, state.frame)
        self.report(f"Counter-attack {self.count}: moved {len(words) - 2} of our players upfield")
        return True

    def _spot_behind(self, man: Point, ball: Point, goal: Point) -> Point:
        """On one of the stick's eight directions, so the slide runs straight at him."""
        run = stick_towards(ball.minus(man), deadzone=1.0)
        if run == NEUTRAL:
            run = stick_towards(goal.minus(man), deadzone=1.0)
        dx, dy = run.right - run.left, run.down - run.up
        step = self.BEHIND / ((dx * dx + dy * dy) ** 0.5 or 1.0)
        return Point(man.x - dx * step, man.y - dy * step)


class StageTrace:
    """Writes the seconds after each staged counter-attack to staged.csv, to see why one fails."""

    COLUMNS = (
        "counter_attack",
        "frame",
        "phase",
        "man_x",
        "man_y",
        "me_x",
        "me_y",
        "gap",
        "ball_x",
        "ball_y",
        "nearest_cover",  # our nearest other player to our goal, in units; the man must be nearer
        "man_to_goal",
        "stick",
    )

    def __init__(self, path: Path, frames: int = 200) -> None:
        self.frames = frames
        self._file = path.open("w", newline="")
        self._writer = csv.writer(self._file)
        self._writer.writerow(self.COLUMNS)
        self._until = -1
        self._number = 0

    def start(self, number: int, frame: int) -> None:
        self._number, self._until = number, frame + self.frames

    def __call__(self, state: GameState, stick: Joystick) -> None:
        if state.frame > self._until:
            return
        man, me, goal = state.their_man, state.me, state.own_goal
        cover = min((p.distance(goal) for p in state.teammates), default=None)
        numbers = (
            None if man is None else man.x,
            None if man is None else man.y,
            None if me is None else me.x,
            None if me is None else me.y,
            None if man is None or me is None else me.distance(man),
            state.ball.x,
            state.ball.y,
            cover,
            None if man is None else man.distance(goal),
        )
        row = ["" if n is None else round(n, 1) for n in numbers]
        self._writer.writerow([self._number, state.frame, state.phase, *row, bc.stick_text(stick)])
        self._file.flush()

    def close(self) -> None:
        self._file.close()


class FullTime:
    """True once the match is over; the same two signs demo.py stops on."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._stopped_since: float | None = None

    def __call__(self, values: Mapping[str, int]) -> bool:
        minute, phase = game_minute(values), values["match.phase"]
        if minute is None or minute < demo.FULL_TIME_MINUTE or phase == PLAY_PHASE:
            self._stopped_since = None
            return False
        if self._stopped_since is None:
            self._stopped_since = self.clock()
        stopped_s = self.clock() - self._stopped_since
        # A stoppage passes through 101 for a frame or two, so it has to last.
        limit = 1.0 if phase == STOPPING_PHASE else demo.FULL_TIME_STOPPED_S
        return stopped_s >= limit


def play_match(
    client: PlayClient,
    bot: Fouler,
    recorder: Callable[[Sample, str], None],
    ram_map: RamMap,
    is_alive: Callable[[], bool] = lambda: True,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    stage: Callable[[GameState, Mapping[str, int]], bool] | None = None,
    trace: Callable[[GameState, Joystick], None] = lambda state, stick: None,
) -> bool:
    """Foul until full time; False if the emulator went away first."""
    if ram_map.player_base is None:
        raise ValueError("RAM map has no player table base")
    over = FullTime(clock)
    last_stick: Joystick | None = None
    last_frame = -1
    while is_alive():
        sample = client.snapshot()
        if sample is None or sample.frame == last_frame:
            sleep(bc.POLL_S)
            continue
        last_frame = sample.frame
        if over(sample.values):
            return True
        try:
            side = bc.human_side(sample)
        except RuntimeError:  # between halves neither team may be ours for a moment
            sleep(bc.POLL_S)
            continue
        recorder(sample, side)
        state = build_state(
            sample.frame, sample.values, side, ram_map.player_base, ram_map.player_record_size
        )
        if stage is not None and stage(state, sample.values):
            continue  # this state is out of date now; decide on the next frame
        stick = bot.decide(state)
        trace(state, stick)
        if stick != last_stick:
            client.set_joystick(stick)
            last_stick = stick
        sleep(bc.POLL_S)
    return False


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    ram_map = load_ram_map(args.ram_map)
    state = state_path(args.state)
    if not state.is_file():
        raise SystemExit(f"{state} not found. Make it once with scripts/save_state.py.")
    if ram_map.player_base is None:
        raise SystemExit("The RAM map has no player table base.")
    other_half = ram_map.player_base + PLAYERS_PER_TEAM * ram_map.player_record_size
    folder = REPO_ROOT / "runs" / "fouls" / args.session
    state_path(folder / "foul001")  # refuses a path with spaces now, not at the first foul
    proc = None if args.attach else demo.start_emulator(args)

    def alive() -> bool:
        return proc is None or proc.poll() is None

    entries = watch_entries(ram_map)
    watch = write_watch(entries, REPO_ROOT / "runs" / "fouls_watch.txt")
    with LuaShell.connect(args.host, args.port) as shell:
        client = BridgeClient(shell)
        client.load_bridge(bc.BRIDGE_LUA)
        client.load_watch(watch, entries)
        recorder = FoulRecorder(client, folder, ram_map.regions, other_half)
        trace = StageTrace(folder / "staged.csv")
        stage = CounterAttack(client, ram_map, trace=trace) if args.stage else None
        print(f"Recording fouls to {folder}. Hands off the joystick; Ctrl-C stops.")
        try:
            for n in range(1, args.matches + 1):
                sm.restore(client, state, sm.JITTER_FRAMES, random.Random())
                sm.wait_for_phase(client, READY_PHASE, args.timeout, is_alive=alive)
                sample = client.snapshot()
                assert sample is not None  # wait_for_phase just read one
                recorder.start_match(sample)
                sm.kick_off(client, PLAY_PHASE, is_alive=alive)
                before = recorder.count
                bot = Fouler(
                    FoulerConfig(
                        slide_range=args.slide_range,
                        last_man=args.style == "last-man",
                        # A foul far out would stop the attack before it can be staged.
                        danger_depth=math.inf if args.stage else FoulerConfig.danger_depth,
                    )
                )
                print(f"Match {n} of {args.matches} has kicked off.")
                finished = play_match(
                    client, bot, recorder, ram_map, alive, stage=stage, trace=trace
                )
                print(f"Match {n}: {bot.slides} slides, {recorder.count - before} fouls.")
                if not finished:
                    break
        except KeyboardInterrupt:
            print("\nStopped.")
        except (OSError, LuaShellError) as exc:
            print(f"Stopped early: {exc}")
        finally:
            with contextlib.suppress(OSError, LuaShellError):
                client.release()
            recorder.close()
            trace.close()
    print(f"{recorder.count} fouls recorded in {folder / 'fouls.csv'}")
    if missing := recorder.missing_states():
        print(f"No save state was written for: {', '.join(missing)}")
    if proc is not None and alive():
        print("FS-UAE stays open; close it when you are done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
