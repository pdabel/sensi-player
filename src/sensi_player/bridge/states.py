"""Save states on disk: where they go, and waiting for the emulator to write them.

FS-UAE writes and reads the files itself (decision 0006), so Python only
picks the path and watches the file system. States hold the game's code and
data, so they live in the git-ignored ``states/`` folder.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from pathlib import Path

from sensi_player.bridge.launcher import REPO_ROOT

STATES_DIR = REPO_ROOT / "states"
SUFFIX = ".uss"
_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")


def state_path(name_or_path: str | Path, states_dir: Path = STATES_DIR) -> Path:
    """Turn ``kickoff`` or ``states/kickoff.uss`` into an absolute ``.uss`` path.

    A bare name goes in ``states_dir``. UAE splits its option line on spaces
    and quick save rewrites a trailing `` N.uss``, so a path with a space or
    quote is refused here rather than half-working inside the emulator.
    """
    text = str(name_or_path)
    path = Path(text) if ("/" in text or "\\" in text) else states_dir / text
    if path.suffix != SUFFIX:
        path = path.with_name(path.name + SUFFIX)
    # Not resolve(): a linked state's fast copy belongs beside the link, not its target.
    path = path.absolute()
    if any(ch.isspace() or ch in "\"'" for ch in str(path)):
        raise ValueError(f"save state path must not contain spaces or quotes: {path}")
    if not _NAME.match(path.name):
        raise ValueError(f"save state name may use letters, digits, '.', '_' and '-': {path.name}")
    return path


def wait_for_file(
    path: Path,
    timeout_s: float = 10.0,
    poll_s: float = 0.1,
    is_alive: Callable[[], bool] = lambda: True,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Block until ``path`` exists and its size stops changing; returns the size in bytes.

    The emulator writes the state between two frames, but it compresses as it
    goes, so the file can be seen half-written for a moment.
    """
    deadline = clock() + timeout_s
    last = -1
    while True:
        if not is_alive():
            raise RuntimeError("FS-UAE exited before the save state was written")
        size = path.stat().st_size if path.exists() else -1
        if size > 0 and size == last:
            return size
        last = size
        if clock() >= deadline:
            raise TimeoutError(f"no save state at {path} after {timeout_s} s")
        sleep(poll_s)
