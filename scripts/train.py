"""Train the bot. The same command starts it, and later carries on where it stopped.

    python scripts/train.py --fs-uae ~/fs-uae/fs-uae

Stop it whenever you like with Ctrl-C, or by closing the terminal: it saves
first. After a crash or a power cut it goes on from the last save, at most
about a minute back. The Mac may sleep in between; training waits for it.

It needs states/kickoff.uss (scripts/save_state.py). Everything goes in
runs/train/<run>/. Open progress.html there to see how it is doing: every so
often the bot is saved as a numbered snapshot and given the same test of 40
tries, and the snapshots that leap ahead are marked. Watch any of them play with
scripts/watch_bot.py. For a fresh start, give another --run name.

Lesson 2, against the computer, starts from many moments of real matches
(scripts/make_states.py) and with what lesson 1 taught. The opponents come on one
by one, as the bot copes:

    python scripts/train.py --fs-uae ~/fs-uae/fs-uae --lesson computer --begin-with lesson1

``--toy`` trains on a crude stand-in pitch instead of the game, in a minute or
two and without FS-UAE, to see that learning, stopping and resuming work.
"""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Sequence
from functools import partial
from pathlib import Path
from types import FrameType

from sensi_player.bridge.launcher import REPO_ROOT
from sensi_player.bridge.states import state_path
from sensi_player.env.lessons import LESSONS
from sensi_player.train.games import Game, training_envs
from sensi_player.train.learner import Learner, load_latest
from sensi_player.train.state_pool import NEAR_GOAL, POOL, pool_states
from sensi_player.train.trainer import TrainConfig, train

RUNS = REPO_ROOT / "runs" / "train"


def add_game_options(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--fs-uae",
        type=Path,
        default=Path(os.environ.get("SENSI_FS_UAE", "fs-uae")),
        help="Lua-patched fs-uae binary (default: $SENSI_FS_UAE, else fs-uae on PATH)",
    )
    p.add_argument("--config", type=Path, default=REPO_ROOT / "configs" / "sensi.fs-uae")
    p.add_argument("--state", default="kickoff", help="save state each try starts from")
    p.add_argument("--toy", action="store_true", help="a stand-in pitch instead of the game")


def game_from(args: argparse.Namespace, folder: Path, varied_starts: bool = False) -> Game | None:
    if args.toy:
        return None
    state = state_path(args.state)
    if not state.is_file():
        raise SystemExit(f"{state} not found. Make it once with scripts/save_state.py.")
    pool: tuple[Path, ...] = ()
    if varied_starts:
        states = state_path(args.state).parent
        pool = pool_states(states / POOL)
        if not pool:
            raise SystemExit("No starting positions yet. Make them with scripts/make_states.py.")
        pool += pool_states(states / NEAR_GOAL)
    return Game(args.fs_uae.expanduser(), args.config, state, folder / "logs", pool)


def learner_from(name: str) -> Learner:
    """The newest save of a run, or a save given as a path."""
    if name.endswith(".npz"):
        return Learner.load(Path(name).expanduser())
    learner = load_latest(RUNS / name)
    if learner is None:
        raise SystemExit(f"Nothing saved in {RUNS / name}.")
    return learner


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    add_game_options(p)
    p.add_argument("--run", help="name of the training run (default: lesson1 or lesson2)")
    p.add_argument(
        "--begin-with", metavar="RUN", help="a new run starts with what this run, or save, can do"
    )
    p.add_argument("--lesson", choices=sorted(LESSONS), default="empty-goal")
    p.add_argument("--copies", type=int, default=4, help="games at once (4 suits Paul's Mac)")
    p.add_argument("--hours", type=float, help="stop by itself after this long")
    p.add_argument("--decisions", type=int, help="stop once it has made this many in all")
    p.add_argument("--report-every", type=float, default=30.0, help="seconds between lines")
    p.add_argument("--seed", type=int, default=0, help="for a new run only")
    args = p.parse_args(argv)
    args.run = args.run or LESSONS[args.lesson].run
    if args.copies < 1:
        p.error("--copies must be at least 1")
    return args


class StopSwitch:
    """Turns Ctrl-C, a closed terminal or a kill into "finish up and save"."""

    def __init__(self) -> None:
        self.pressed = False
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, self._press)

    def __call__(self) -> bool:
        return self.pressed

    def _press(self, signum: int, frame: FrameType | None) -> None:
        if self.pressed and signum == signal.SIGINT:
            raise KeyboardInterrupt  # pressed twice: something hangs, so leave at once
        self.pressed = True


def open_run(folder: Path, args: argparse.Namespace) -> Learner:
    learner = load_latest(folder)
    if learner is None:
        if args.begin_with:
            learner = learner_from(args.begin_with).for_lesson(args.lesson, args.seed)
        else:
            learner = Learner.new(args.lesson, seed=args.seed)
        print(f"New run {args.run}, lesson {learner.lesson}.")
        return learner
    if learner.lesson != args.lesson:
        raise SystemExit(f"Run {args.run} is on lesson {learner.lesson}. Use another --run.")
    p = learner.progress
    print(
        f"Carrying on with run {args.run}: {p.decisions:,} decisions, "
        f"{p.goals:,} goals in {p.episodes:,} tries, {p.seconds / 3600:.1f} h so far."
    )
    return learner


def keep_awake() -> None:
    """No idle sleep while this process lives; closing the lid still sleeps."""
    if sys.platform == "darwin" and shutil.which("caffeinate"):
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])


def lock(folder: Path) -> object:
    """Refuse to train one run twice at once: each would overwrite the other's saves."""
    import fcntl

    folder.mkdir(parents=True, exist_ok=True)
    handle = (folder / "lock").open("w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise SystemExit(f"{folder.name} is already training in another window.") from None
    return handle


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    folder = RUNS / args.run
    held = lock(folder)
    game = game_from(args, folder, LESSONS[args.lesson].varied_starts)
    stop = StopSwitch()
    learner = open_run(folder, args)
    os.nice(10)  # the Mac's own apps go first
    keep_awake()
    print("Training. Ctrl-C stops and saves; the same command carries on.")
    print(f"Progress chart: {folder / 'progress.html'}", flush=True)
    config = TrainConfig(
        max_decisions=args.decisions,
        max_seconds=None if args.hours is None else args.hours * 3600,
        report_every_s=args.report_every,
    )
    envs = partial(training_envs, game, args.copies, LESSONS[learner.lesson].env)
    train(
        learner,
        envs,
        folder,
        config,
        stop,
        say=partial(print, flush=True),
        test_opponents=LESSONS[learner.lesson].test_opponents,
    )
    p = learner.progress
    print(f"Saved at {p.decisions:,} decisions, {p.goals:,} goals. Run it again to carry on.")
    del held
    return 0


if __name__ == "__main__":
    sys.exit(main())
