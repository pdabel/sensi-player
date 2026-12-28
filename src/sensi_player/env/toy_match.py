"""A crude stand-in for the game, so training can be tried without FS-UAE.

It answers like ``bridge.stepper.PipeStepper``, with rows of RAM values, so
everything above the bridge runs as it does for real: the environment, the
lessons, the learner, stopping and resuming. The football is only just good
enough for "run to the ball, take it to the goal, shoot" to be the answer. How
well a policy does here says nothing about the real game.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from sensi_player.bridge.client import Sample
from sensi_player.bridge.joystick import Joystick
from sensi_player.env.slides import slide_fields
from sensi_player.game.match_view import (
    GOAL_HALF_WIDTH,
    HALF_LENGTH,
    HALF_WIDTH,
    PITCH_CENTRE,
    view_fields,
)
from sensi_player.game.ram_map import RamMap
from sensi_player.game.restarts import PLAY_PHASE, READY_PHASE, STOPPING_PHASE
from sensi_player.game.state import PLAYERS_PER_TEAM

RUN = 1.6  # pitch units per frame
KICK = 6.0
ROLL = 0.97  # share of its speed the ball keeps each frame
REACH = 8.0  # pitch units
PAUSE = 50  # frames; every stoppage is followed by a kick-off for us
KEEPER_REACH = 12.0  # to each side; he stands still in the middle
STRIKER = 10  # the only man of ours who moves
THEIR_KEEPER = PLAYERS_PER_TEAM
A_BLOCK, B_BLOCK = 0x1000, 0x2000  # any two different pointers will do


class ToyMatch:
    """We are block A and attack the bottom goal; their keeper saves what he can reach."""

    def __init__(self, ram_map: RamMap) -> None:
        assert ram_map.player_base is not None
        base, size = ram_map.player_base, ram_map.player_record_size
        self._records = [base + k * size for k in range(2 * PLAYERS_PER_TEAM)]
        fields = view_fields(ram_map) + slide_fields(ram_map)
        self._names = {f.addr: f.name for f in fields if f.ptr is None}
        self._zero = {f.name: 0 for f in fields}
        self._frame = 0
        self._stopped = 0  # frames since play stopped
        self._kick_off()

    def _kick_off(self) -> None:
        self._stopped = 0
        self._row = dict(self._zero)
        self._row |= {
            "team_a.human_flag": 1,
            "team_a.opposing_team_ptr": B_BLOCK,
            "team_b.opposing_team_ptr": A_BLOCK,
            "team_a.first_player_ptr": self._records[0],
            "team_b.first_player_ptr": self._records[PLAYERS_PER_TEAM],
            "team_a.controlled_player_ptr": self._records[STRIKER],
            "match.ball_carrier_ptr": self._records[STRIKER],
            "match.team_in_possession_ptr": A_BLOCK,
            "match.phase": READY_PHASE,
        }
        self._ball = [PITCH_CENTRE.x, PITCH_CENTRE.y]
        self._speed = [0.0, 0.0]
        self._me = [PITCH_CENTRE.x, PITCH_CENTRE.y - 1]
        for k in range(2 * PLAYERS_PER_TEAM):
            self._row[f"player{k:02d}.x"] = 60 + 40 * (k % PLAYERS_PER_TEAM)
            self._row[f"player{k:02d}.y"] = 200 if k < PLAYERS_PER_TEAM else 540
        self._row[f"player{THEIR_KEEPER:02d}.x"] = round(PITCH_CENTRE.x)
        self._row[f"player{THEIR_KEEPER:02d}.y"] = round(PITCH_CENTRE.y + HALF_LENGTH) - 10

    def step(self, stick: Joystick, frames: int) -> Sample:
        for _ in range(frames):
            self._one_frame(stick)
        return self._sample()

    def load_state(self, path: Path) -> Sample:
        self._kick_off()
        if path.is_file():
            saved = json.loads(path.read_text())
            self._row, self._ball, self._speed, self._me = saved
        return self._sample()

    def save_state(self, path: Path) -> None:
        path.write_text(json.dumps([self._row, self._ball, self._speed, self._me]))

    def write_words(self, words: Mapping[int, int]) -> None:
        for addr, value in words.items():
            self._row[self._names[addr]] = value

    def is_running(self) -> bool:
        return True

    def close(self) -> None:
        pass

    def _one_frame(self, stick: Joystick) -> None:
        self._frame += 1
        phase = self._row["match.phase"]
        if phase == STOPPING_PHASE:
            self._stopped += 1
            if self._stopped > PAUSE:
                scores = {k: v for k, v in self._row.items() if k.startswith("score.")}
                self._kick_off()
                self._row |= scores
            return
        if phase == READY_PHASE and stick.fire:
            self._row["match.phase"] = PLAY_PHASE
        elif phase != PLAY_PHASE:
            return
        way = (int(stick.right) - int(stick.left), int(stick.down) - int(stick.up))
        length = (way[0] ** 2 + way[1] ** 2) ** 0.5 or 1.0
        for axis in (0, 1):
            self._me[axis] += RUN * way[axis] / length
        gap = max(abs(self._me[axis] - self._ball[axis]) for axis in (0, 1))
        if gap < REACH and way != (0, 0):
            pace = KICK if stick.fire else RUN * 1.3
            self._speed = [pace * way[axis] / length for axis in (0, 1)]
        for axis in (0, 1):
            self._ball[axis] += self._speed[axis]
            self._speed[axis] *= ROLL
        self._referee()

    def _referee(self) -> None:
        x, y = self._ball[0] - PITCH_CENTRE.x, self._ball[1] - PITCH_CENTRE.y
        keeper_x = self._row[f"player{THEIR_KEEPER:02d}.x"]
        if y >= HALF_LENGTH - 10 and abs(self._ball[0] - keeper_x) < KEEPER_REACH:
            self._row["match.phase"] = STOPPING_PHASE
        elif abs(y) >= HALF_LENGTH or abs(x) >= HALF_WIDTH:
            self._row["match.phase"] = STOPPING_PHASE
            if abs(x) < GOAL_HALF_WIDTH:
                self._row["score.team_a" if y > 0 else "score.team_b"] += 1

    def _sample(self) -> Sample:
        row = self._row
        for axis, name in ((0, "x"), (1, "y")):
            whole = int(self._ball[axis] // 1)
            row[f"ball.{name}"] = whole
            row[f"ball.{name}_frac"] = int((self._ball[axis] - whole) * 65536)
            row[f"player{STRIKER:02d}.{name}"] = round(self._me[axis])
        return Sample(self._frame, dict(row))
