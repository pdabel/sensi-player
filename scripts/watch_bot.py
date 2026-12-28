"""Watch the bot play, or count how often it scores.

    python scripts/watch_bot.py --fs-uae ~/fs-uae/fs-uae                  # as it is now
    python scripts/watch_bot.py --fs-uae ~/fs-uae/fs-uae --save 0         # before training
    python scripts/watch_bot.py --fs-uae ~/fs-uae/fs-uae --save 12        # snapshot 12
    python scripts/watch_bot.py --list                                   # what there is
    python scripts/watch_bot.py --fs-uae ~/fs-uae/fs-uae --fast --tries 50

A window shows the game at normal speed, in exact timing. ``--fast`` hides it
and only counts. You can watch while training goes on; it reads the last save.
``--match`` plays whole matches against the computer from kick-off and counts
wins, draws and defeats; with ``--fast`` several at once. That is lesson 2's exam:

    python scripts/watch_bot.py --fs-uae ~/fs-uae/fs-uae --run lesson2 --match --fast --tries 20

The bot picks its moves by chance, as in training; ``--best`` always takes the
one it likes most.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import numpy as np
import train as training

from sensi_player.env.lessons import LESSONS, WHOLE_MATCH
from sensi_player.env.sensi_env import EnvConfig, SensiEnv
from sensi_player.game.state import PLAYERS_PER_TEAM
from sensi_player.train.games import single_env, training_envs
from sensi_player.train.learner import Learner, load_latest
from sensi_player.train.snapshots import (
    DECISIONS_PER_S,
    Try,
    play_tries,
    read_snapshots,
    snapshot_path,
)
from sensi_player.train.trainer import describe

WORDS = {
    "goal": "GOAL!",
    "conceded": "own goal",
    "out": "play stopped, no goal",
    "time": "ran out of time",
    "stuck": "play never resumed",
    "half": "end of the half",
    "lost": "the emulator stopped",
    "win": "won",
    "draw": "drew",
    "defeat": "lost",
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
    p.add_argument("--run", default="lesson1", help="name of the training run")
    p.add_argument("--match", action="store_true", help="whole matches against the computer")
    p.add_argument("--opponents", type=int, help="on the pitch, 0 to 11, keeper first")
    p.add_argument("--copies", type=int, default=4, help="matches at once with --match --fast")
    p.add_argument("--tries", type=int, default=10)
    p.add_argument("--fast", action="store_true", help="no window, as fast as it goes")
    p.add_argument("--best", action="store_true", help="always the likeliest move")
    p.add_argument("--seed", type=int, default=1)
    args = p.parse_args(argv)
    if args.opponents is not None and not 0 <= args.opponents <= PLAYERS_PER_TEAM:
        p.error("--opponents must be 0 to 11")
    return args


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
        score = f"{info['score_us']}-{info['score_them']}, " if "score_us" in info else ""
        print(f"Try {n}: {WORDS[info['outcome']]} ({score}{seconds:.0f} s)", flush=True)
    return outcomes


def print_match(t: Try) -> None:
    print(f"{WORDS[t.outcome].capitalize()} {t.score[0]}-{t.score[1]}", flush=True)


def many_matches(
    args: argparse.Namespace, learner: Learner, folder: Path, config: EnvConfig
) -> Counter[str]:
    envs = training_envs(training.game_from(args, folder), args.copies, config)
    try:
        played = play_tries(
            envs, learner.policy, args.tries, args.seed, lambda: False, report=print_match
        )
    finally:
        envs.close()
    us, them = (sum(t.score[i] for t in played) for i in (0, 1))
    print(f"Goals: {us} for, {them} against.")
    return Counter(t.outcome for t in played)


def print_matches(outcomes: Counter[str]) -> None:
    print(f"Won {outcomes['win']}, drew {outcomes['draw']}, lost {outcomes['defeat']}.")


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    folder = training.RUNS / args.run
    if args.list:
        for s in read_snapshots(folder):
            print(describe(s))
        return 0
    learner = open_save(folder, args.save)
    print(f"{args.run}, after {learner.progress.decisions:,} decisions of training.")
    training.keep_awake()
    lesson = LESSONS[learner.lesson]
    config = WHOLE_MATCH if args.match else lesson.env
    if args.opponents is not None:
        config = replace(config, opponents=(args.opponents,))
    if args.match and args.fast:
        print_matches(many_matches(args, learner, folder, config))
        return 0
    game = training.game_from(args, folder, lesson.varied_starts and not args.match)
    env = single_env(game, config, show=not args.fast)
    try:
        outcomes = play(env, learner, args.tries, args.seed, args.best)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0
    finally:
        env.close()
    if args.match:
        print_matches(outcomes)
        return 0
    print(f"Scored in {outcomes['goal']} of {args.tries} tries.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
