"""Watch the bot play, or count how often it scores.

    python scripts/watch_bot.py --fs-uae ~/fs-uae/fs-uae                  # as it is now
    python scripts/watch_bot.py --fs-uae ~/fs-uae/fs-uae --save 0         # before training
    python scripts/watch_bot.py --fs-uae ~/fs-uae/fs-uae --save 12        # snapshot 12
    python scripts/watch_bot.py --list                                   # what there is
    python scripts/watch_bot.py --fs-uae ~/fs-uae/fs-uae --fast --tries 50

A window shows the game at normal speed, in exact timing. ``--fast`` hides it
and only counts. You can watch while training goes on; it reads the last save.
The bot picks its moves by chance, as in training; ``--best`` always takes the
one it likes most.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import train as training

from sensi_player.env.lessons import LESSONS
from sensi_player.env.sensi_env import SensiEnv
from sensi_player.train.games import single_env
from sensi_player.train.learner import Learner, load_latest
from sensi_player.train.snapshots import DECISIONS_PER_S, read_snapshots, snapshot_path
from sensi_player.train.trainer import describe

WORDS = {
    "goal": "GOAL!",
    "conceded": "own goal",
    "out": "play stopped, no goal",
    "time": "ran out of time",
    "half": "end of the half",
    "lost": "the emulator stopped",
}


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    training.add_game_options(p)
    p.add_argument(
        "--save",
        default="latest",
        help="latest, a snapshot's number (0 is untrained) or a file such as lesson1.npz",
    )
    p.add_argument("--list", action="store_true", help="list the snapshots and stop")
    p.add_argument("--tries", type=int, default=10)
    p.add_argument("--fast", action="store_true", help="no window, as fast as it goes")
    p.add_argument("--best", action="store_true", help="always the likeliest move")
    p.add_argument("--seed", type=int, default=1)
    return p.parse_args(argv)


def open_save(folder: Path, name: str) -> Learner:
    if name == "latest":
        learner = load_latest(folder)
        if learner is None:
            raise SystemExit(f"Nothing saved in {folder} yet. Start with scripts/train.py.")
        return learner
    path = snapshot_path(folder, int(name)) if name.isdigit() else Path(name).expanduser()
    if not path.is_file():
        raise SystemExit(f"No snapshot {name} in {folder}. See them with --list.")
    return Learner.load(path)


def play(env: SensiEnv, learner: Learner, tries: int, seed: int, best: bool) -> Counter[str]:
    rng = np.random.default_rng(seed)
    outcomes: Counter[str] = Counter()
    for n in range(1, tries + 1):
        obs, _ = env.reset(seed=seed if n == 1 else None)
        while True:
            row = obs[None]
            moves = learner.policy.best(row) if best else learner.policy.sample(row, rng)[0]
            obs, _, ended, cut, info = env.step(moves[0])
            if ended or cut:
                break
        outcomes[info["outcome"]] += 1
        seconds = info["steps"] / DECISIONS_PER_S
        print(f"Try {n}: {WORDS[info['outcome']]} ({seconds:.0f} s)", flush=True)
    return outcomes


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    folder = training.RUNS / args.run
    if args.list:
        for s in read_snapshots(folder):
            print(describe(s))
        return 0
    learner = open_save(folder, args.save)
    print(f"{args.run}, after {learner.progress.decisions:,} decisions of training.")
    env = single_env(training.game_from(args, folder), LESSONS[learner.lesson], show=not args.fast)
    try:
        outcomes = play(env, learner, args.tries, args.seed, args.best)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0
    finally:
        env.close()
    print(f"Scored in {outcomes['goal']} of {args.tries} tries.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
