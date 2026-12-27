"""Collect moments of real matches for lesson 2 to start from.

    python scripts/make_states.py --fs-uae ~/fs-uae/fs-uae --player lesson1

The bot plays the computer in a hidden, fast copy of the game while the match is
saved every few seconds of play. That takes a few minutes and about 300 KB a
moment, in states/moments/. Run it again to add more; delete the folder
to start over. The files hold the game's code, so they stay out of git.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

import train as training

from sensi_player.bridge.states import state_path
from sensi_player.env.lessons import WHOLE_MATCH
from sensi_player.train.games import single_env
from sensi_player.train.learner import Learner
from sensi_player.train.state_pool import POOL, fill_pool, pool_states


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    training.add_game_options(p)
    p.add_argument("--player", help="training run, or save, that plays; default an untrained bot")
    p.add_argument("--count", type=int, default=100)
    p.add_argument("--seed", type=int, default=0)
    return p.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    learner = training.learner_from(args.player) if args.player else Learner.new("computer")
    folder = state_path(args.state).parent / POOL
    # Another seed each time, or a second run would save the same moments again.
    seed = args.seed + len(pool_states(folder))
    env = single_env(training.game_from(args, training.RUNS / "states"), WHOLE_MATCH, show=False)
    training.keep_awake()
    try:
        good = fill_pool(env, learner.policy, folder, args.count, seed)
    finally:
        env.close()
    print(f"{good} of {args.count} moments are good; {len(pool_states(folder))} in {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
