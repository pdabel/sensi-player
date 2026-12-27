"""Turn a save state made in exact timing into one that runs in fast timing.

A save state remembers whether the A500 was emulated cycle-exactly. Restoring
an exact one and then switching to fast timing froze the real game for good in
about one switch in nine, and always at the first frame of kickoff.uss
(docs/ram_notes.md, 27 Dec 2026). So the switch is made once, here, checked,
and saved; restoring the result needs no switch.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from sensi_player.bridge.joystick import NEUTRAL
from sensi_player.bridge.launcher import LaunchConfig
from sensi_player.bridge.states import wait_for_file
from sensi_player.bridge.stepper import FAST_CONFIG, PipeStepper, StepperError
from sensi_player.bridge.watch import WatchEntry

FIRST_WAIT_FRAMES = 100  # idle time before the switch, 2 s at 50 Hz PAL
ATTEMPTS = 5


def fast_state_path(path: Path) -> Path:
    """``states/kickoff.uss`` becomes ``states/kickoff_fast.uss``."""
    return path.with_name(f"{path.stem}_fast{path.suffix}")


def make_fast_state(
    launch_config: LaunchConfig, exact: Path, entries: list[WatchEntry], marker_addr: int
) -> Path:
    """Save a fast-timing copy of ``exact`` beside it and return its path.

    The copy is a couple of seconds later in the match, with the stick let go.
    """
    out = fast_state_path(exact)
    config = replace(launch_config, step_config="")
    stepper = PipeStepper(config, entries, marker_addr)
    try:
        for attempt in range(ATTEMPTS):
            stepper.load_state(exact)
            # A freeze depends on the exact moment, so each try waits a little longer.
            stepper.step(NEUTRAL, FIRST_WAIT_FRAMES + 7 * attempt)
            stepper.set_options(FAST_CONFIG)
            if not stepper.is_running():
                continue
            stepper.save_state(out)
            stepper.step(NEUTRAL, 5)
            wait_for_file(out)
            stepper.load_state(out)
            if stepper.is_running():
                return out
            out.unlink()
    finally:
        stepper.close()
    raise StepperError(f"{exact} froze in fast timing {ATTEMPTS} times")
