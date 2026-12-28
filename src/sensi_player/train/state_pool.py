"""Many different moments of real matches, to start tries from.

A bot that always starts at the same kick-off learns one good move from there.
So it plays matches against the computer while the game is saved every so
often in open play: either team on the ball, all over the pitch, in both halves.
The game's own save states are used rather than made-up positions, so
speeds, run-ups and the computer's plans all fit together.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np

from sensi_player.bridge.states import SUFFIX, wait_for_file
from sensi_player.env.actions import ACTION_COUNT
from sensi_player.env.sensi_env import SensiEnv
from sensi_player.game.match_view import HALF_LENGTH, MatchView
from sensi_player.train.network import Policy

POOL = "moments"  # folder beside the kick-off state; saved in fast timing
NEAR_GOAL = "near_goal"  # the same, for moments on the ball near their goal
MOST_DECISIONS = 5000  # per moment, on average; a bot that never gets there must not hang
ON_THE_BALL = 20.0  # pitch units from the ball to our man
GAP_DECISIONS = (75, 200)  # of play between two saves, 6 to 16 s of game time
RANDOM_SHARE = 0.3  # of the stretches between saves are played at random, for variety


def pool_states(folder: Path) -> tuple[Path, ...]:
    return tuple(sorted(folder.glob(f"*{SUFFIX}")))


def on_the_ball_near_goal(view: MatchView) -> bool:
    """Our man has the ball in the third nearest their goal."""
    if view.my_man is None or not view.we_touched_last:
        return False
    close = view.us[view.my_man].at.distance(view.ball) <= ON_THE_BALL
    return close and HALF_LENGTH / 3 <= view.ball.y < HALF_LENGTH


def fill_pool(
    env: SensiEnv,
    policy: Policy,
    folder: Path,
    count: int,
    seed: int,
    say: Callable[[str], None] = print,
    wait: Callable[[Path], object] = wait_for_file,
    wanted: Callable[[MatchView], bool] = lambda _: True,
    random_share: float = RANDOM_SHARE,
) -> int:
    """Play whole matches and save ``count`` moments in ``folder``; returns how many are good.

    ``env`` runs in fast timing. Only ``wanted`` moments are saved, and those that
    come back frozen are deleted.
    """
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    first = 1 + max((int(p.stem) for p in pool_states(folder) if p.stem.isdigit()), default=0)
    made: list[Path] = []
    obs, _ = env.reset(seed=seed)
    left, at_random = _next_stretch(rng, random_share)
    for _ in range(count * MOST_DECISIONS):
        if len(made) == count:
            break
        move = (
            np.int64(rng.integers(ACTION_COUNT))
            if at_random
            else policy.sample(obs[None], rng)[0][0]
        )
        view = env.view
        saving = None
        if view is not None and view.in_play:
            left -= 1
            if left <= 0 and wanted(view):
                saving = folder / f"{first + len(made):04d}{SUFFIX}"
                env.save_state(saving)
                left, at_random = _next_stretch(rng, random_share)
        obs, _, ended, cut, info = env.step(move)
        if saving is not None and "emulator_lost" not in info:
            wait(saving)
            made.append(saving)
            if len(made) % 10 == 0:
                say(f"{len(made)} of {count} moments saved")
        if ended or cut:
            obs, _ = env.reset()
    good = 0
    for path in made:
        if env.is_good_start(path):
            good += 1
        else:
            path.unlink()
    return good


def _next_stretch(rng: np.random.Generator, random_share: float) -> tuple[int, bool]:
    return int(rng.integers(*GAP_DECISIONS)), bool(rng.random() < random_share)
