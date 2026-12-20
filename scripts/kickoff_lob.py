"""Find the kick-off lob: replay one kick-off with every kick and aftertouch, keep the goals.

    python scripts/kickoff_lob.py --fs-uae ~/fs-uae/fs-uae --state kickoff

FS-UAE boots and switches to warp speed. Each try restores
states/kickoff.uss, waits until the kicker accepts fire, then plays one
recipe: aim, fire tap, a pause, aftertouch. The game is the same frame for
frame after every restore, so each recipe needs only one try. Results go to
runs/kickoff_lob/<session>/:

- results.csv: one row per recipe (goal, who touched the ball, how high it went).
- recipes.md: the best scoring recipes as frame-by-frame stick moves, most
  forgiving first, each also retried a few frames late to see how much a
  human's slower start matters.
- paths/<recipe>.csv: the ball's flight for every goal.

If the computer kicks off in that state, the script first lets the game
run hands off until our team kicks off (after conceding, or at half time)
and saves that as states/kickoff_ours.uss, which later runs reuse.

The first run finds when the kicker accepts fire (about ten tries), then
sweeps the grid; --limit N stops early for a quick look, and --resume
<session> carries on where a run stopped. Keep hands off the stick. States
and runs/ hold the game: neither goes in git.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import start_match as sm

from sensi_player.bridge.client import BridgeClient
from sensi_player.bridge.joystick import NEUTRAL, Joystick
from sensi_player.bridge.launcher import REPO_ROOT, LaunchConfig, launch, wait_for_port
from sensi_player.bridge.lua_shell import DEFAULT_HOST, DEFAULT_PORT, LuaShell
from sensi_player.bridge.states import state_path, wait_for_file
from sensi_player.bridge.watch import WatchEntry, write_watch
from sensi_player.drills import kickoff_lob as kl
from sensi_player.game.ram_map import RamMap, load_ram_map

RUNS = REPO_ROOT / "runs" / "kickoff_lob"
WATCH = (
    "match.phase",
    "match.sub_state",
    "match.ball_carrier_ptr",
    "match.team_in_possession_ptr",
    "score.team_a",
    "score.team_b",
    "team_a.human_flag",
    "team_b.human_flag",
    "ball.x",
    "ball.y",
    "ball_shadow.x",
    "ball_shadow.y",
    "player00.y",
    "player11.y",
    "input.fire_power_counter",
)
# Rows sampled before the restore lands belong to the last try; skip them.
SETTLE_FRAMES = 3
TRY_TIMEOUT_S = 120.0  # wall clock, even without warp a try lasts under 20 s
LEAD_IN_MAX = 1600  # 32 s of line-up; more means our team does not kick off
POLL_S = 0.01
# Fire held this long while searching for the first accepted frame. Two
# frames, in case the game reads the stick every other frame; the found
# frame may therefore be one early, which every recipe shares.
PROBE_HOLD = 2
MAKE_STATE_FRAMES = 50 * 60 * 15  # 15 minutes of play at 50 Hz
MAKE_STATE_TIMEOUT_S = 3600.0  # wall clock, in case warp is off


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--state", default="kickoff", help="save state at the line-up (name or path)")
    p.add_argument("--fs-uae", type=Path, default=Path("fs-uae"), help="patched fs-uae binary")
    p.add_argument("--config", type=Path, default=REPO_ROOT / "configs" / "sensi.fs-uae")
    p.add_argument("--ram-map", type=Path, default=REPO_ROOT / "configs" / "ram_map.yaml")
    p.add_argument("--attach", action="store_true", help="use an FS-UAE that is already running")
    p.add_argument("--no-warp", action="store_true", help="run at normal speed (to watch)")
    p.add_argument("--aims", default="F,FL,FR", help="kick directions, relative to the attack")
    p.add_argument("--holds", default="1,2,3,5,8,12,18", help="fire held, frames")
    p.add_argument(
        "--afters", default="B,BL,BR,L,R,F,FL,FR,-", help="aftertouch directions; - for none"
    )
    p.add_argument("--delays", default="0,3,6,10", help="frames between fire and aftertouch")
    p.add_argument("--lengths", default="4,8,16,32", help="aftertouch held, frames")
    p.add_argument(
        "--passes",
        default="-",
        help="kick-off pass directions before the shot, e.g. L,R,F; - shoots straight away",
    )
    p.add_argument("--gaps", default="10,20,30,45", help="frames from the pass to the shot")
    p.add_argument("--pre-aim", type=int, default=3, help="frames the aim is held before fire")
    p.add_argument("--waits", default="2,5,10,20", help="late starts tried on the best recipes")
    p.add_argument("--top", type=int, default=10, help="best recipes to retry late and report")
    p.add_argument("--lead-in", type=int, help="skip the search for when fire is accepted")
    p.add_argument("--limit", type=int, help="stop after this many new tries")
    p.add_argument("--resume", help="session folder name in runs/kickoff_lob to carry on")
    p.add_argument("--exit", action="store_true", help="close FS-UAE at the end")
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    return p.parse_args(argv)


@dataclass
class Trial:
    """One replay's outcome plus the ball's path, for goals worth looking at."""

    outcome: kl.Outcome
    path: list[tuple[int, int, int, int, int]] = field(default_factory=list)
    dropped: int = 0


@dataclass(frozen=True)
class Setup:
    """What every try shares: the state, when fire is accepted and which way we attack."""

    state: Path
    geo: kl.Geometry
    side: str
    attack_up: bool
    lead_in: int


def replay(
    client: BridgeClient,
    state: Path,
    plan: Sequence[tuple[Joystick, int]],
    feed: Callable[[int, dict[str, int]], bool],
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    timeout_s: float = TRY_TIMEOUT_S,
) -> int:
    """Restore ``state`` with ``plan`` staged; feed frames (counted from its start) until done.

    Returns how many sampled frames the bridge dropped, which happens only
    if this loop falls behind the emulator by more than 10 game seconds.
    """
    client.drain()
    client.clear_stage()
    for stick, frames in plan:
        client.stage(stick, frames)
    client.load_state_staged(state)
    start: int | None = None
    dropped = 0
    deadline = clock() + timeout_s
    while True:
        drained = client.drain()
        dropped += drained.dropped
        if start is None:
            start = client.started()
        for sample in drained.samples:
            if start is None or sample.frame < start + SETTLE_FRAMES:
                continue
            if feed(sample.frame - start, sample.values):
                return dropped
        if clock() > deadline:
            raise TimeoutError("a replay ran past its time limit; is FS-UAE paused?")
        sleep(POLL_S)


def look(client: BridgeClient, state: Path) -> dict[str, int]:
    """Values a few frames into the restored line-up, before anyone moves."""
    seen: dict[str, int] = {}

    def keep(rel: int, values: dict[str, int]) -> bool:
        seen.update(values)
        return rel >= SETTLE_FRAMES + 2

    replay(client, state, [(NEUTRAL, 10)], keep)
    return seen


def make_our_kick_off(
    client: BridgeClient,
    state: Path,
    out: Path,
    block: int,
    is_alive: Callable[[], bool] = lambda: True,
) -> Path:
    """Let the game run hands off from ``state`` until we kick off, and save that line-up.

    Our idle team concedes sooner or later, and the second half starts with
    the other team's kick-off, so one comes within a half. The game waits
    for our fire press, so the line-up is still on when the save lands.
    """
    print(f"The computer kicks off in {state.name}; letting it play until we kick off...")
    found: list[int] = []

    def watch(rel: int, values: dict[str, int]) -> bool:
        if kl.our_kick_off(values, block):
            found.append(rel)
            return True
        if rel > MAKE_STATE_FRAMES:
            raise SystemExit("No kick-off for our team in 15 minutes of play; save one by hand.")
        return False

    replay(client, state, [(NEUTRAL, 1)], watch, timeout_s=MAKE_STATE_TIMEOUT_S)
    sample = client.snapshot()
    if sample is None or not kl.our_kick_off(sample.values, block):
        raise SystemExit("Our kick-off line-up ended before it could be saved; run again.")
    size = save_and_wait(client, out, is_alive)
    print(f"Saved our kick-off ({found[0] // 50} s of play in) to {out} ({size // 1024} KB).")
    return out


def save_and_wait(client: BridgeClient, path: Path, is_alive: Callable[[], bool]) -> int:
    client.save_state(path)
    return wait_for_file(path, is_alive=is_alive)


def run_trial(client: BridgeClient, setup: Setup, recipe: kl.Recipe) -> Trial:
    press = setup.lead_in + recipe.press_frame()
    judge = kl.Judge(press, setup.geo, setup.side)
    trial = Trial(judge.outcome)

    def feed(rel: int, values: dict[str, int]) -> bool:
        if judge.outcome.kicked_at >= 0:
            trial.path.append(
                (
                    rel,
                    values["ball.x"],
                    values["ball.y"],
                    values["ball_shadow.x"],
                    values["ball_shadow.y"],
                )
            )
        return judge.feed(rel, values)

    plan = kl.steps(recipe, setup.lead_in, setup.attack_up)
    trial.dropped = replay(client, setup.state, plan, feed)
    return trial


def kicks(client: BridgeClient, setup: Setup, lead_in: int, pre_aim: int) -> bool:
    probe = kl.Recipe("F", PROBE_HOLD, kl.NONE, 0, 0, pre_aim)
    return run_trial(client, replace(setup, lead_in=lead_in), probe).outcome.kicked_at >= 0


def find_lead_in(client: BridgeClient, setup: Setup, pre_aim: int) -> int:
    """Idle frames after the restore before a recipe can start, by bisection.

    With that many idle frames, the aim is held ``pre_aim`` frames and the
    fire press lands on the first frame the kicker takes it.

    Early presses are ignored while the players walk to their places, and
    pressing later still kicks, so "does it kick" flips once.
    """
    lo, hi = -1, 50
    while not kicks(client, setup, hi, pre_aim):
        print(f"  no kick-off when pressing at frame {hi}", flush=True)
        lo, hi = hi, hi * 2
        if hi > LEAD_IN_MAX:
            raise SystemExit(
                "Pressing fire never kicked off. Does the port 1 team kick off in this state?"
            )
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if kicks(client, setup, mid, pre_aim):
            hi = mid
        else:
            lo = mid
    return hi


def load_results(path: Path) -> dict[str, tuple[kl.Recipe, kl.Outcome]]:
    if not path.exists():
        return {}
    with path.open(newline="") as f:
        return {row["key"]: kl.from_row(row) for row in csv.DictReader(f)}


class ResultsFile:
    """results.csv, appended one row per try so a crash loses at most one."""

    def __init__(self, path: Path) -> None:
        self.path = path
        new = not path.exists()
        self._f = path.open("a", newline="")
        self._w = csv.DictWriter(self._f, fieldnames=kl.CSV_FIELDS)
        if new:
            self._w.writeheader()

    def add(self, recipe: kl.Recipe, trial: Trial) -> None:
        self._w.writerow(kl.to_row(recipe, trial.outcome, trial.dropped))
        self._f.flush()

    def close(self) -> None:
        self._f.close()


def save_path(folder: Path, recipe: kl.Recipe, trial: Trial) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / f"{recipe.key()}.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["frame", "ball_x", "ball_y", "shadow_x", "shadow_y"])
        w.writerows(trial.path)


def sweep(
    client: BridgeClient,
    setup: Setup,
    recipes: Sequence[kl.Recipe],
    results: dict[str, tuple[kl.Recipe, kl.Outcome]],
    out: ResultsFile,
    paths: Path,
    limit: int | None,
    label: str,
) -> int:
    todo = [r for r in recipes if r.key() not in results]
    if limit is not None:
        todo = todo[:limit]
    print(f"{label}: {len(todo)} tries to run ({len(recipes) - len(todo)} done before).")
    t0 = time.monotonic()
    goals = 0
    for i, recipe in enumerate(todo, 1):
        trial = run_trial(client, setup, recipe)
        results[recipe.key()] = (recipe, trial.outcome)
        out.add(recipe, trial)
        if trial.outcome.goal:
            goals += 1
            save_path(paths, recipe, trial)
            o = trial.outcome
            clean = "clean" if o.clean else f"touched by {o.touches}"
            print(f"  GOAL {recipe.key()} ({clean}, lift {trial.outcome.max_lift})", flush=True)
        if i % 25 == 0 or i == len(todo):
            per = (time.monotonic() - t0) / i
            left = (len(todo) - i) * per / 60
            print(f"  {i}/{len(todo)}, {goals} goals, {per:.1f} s a try, {left:.0f} min left")
    return goals


def grid_only(
    results: dict[str, tuple[kl.Recipe, kl.Outcome]],
) -> dict[str, tuple[kl.Recipe, kl.Outcome]]:
    """Late-start tries are checks on a recipe, not candidates of their own."""
    return {k: v for k, v in results.items() if v[0].wait == 0}


def write_report(
    path: Path,
    setup: Setup,
    ranked: Sequence[kl.Ranked],
    results: dict[str, tuple[kl.Recipe, kl.Outcome]],
    waits: Sequence[int],
) -> None:
    """recipes.md: the ranked recipes as stick moves, with their late-start checks."""
    way = "up" if setup.attack_up else "down"
    grid = [o for r, o in results.values() if r.wait == 0]
    goals = sum(o.goal for o in grid)
    total = len(grid)
    lines = [
        "# Kick-off lob recipes",
        "",
        f"State `{setup.state.name}`. Port 1 attacks {way} the screen. "
        f"Recipes start {setup.lead_in} frames ({setup.lead_in * kl.FRAME_MS} ms) after the "
        f"restore, timed so the fire press lands on the first frame the kicker takes it. "
        f"{goals} goals in {total} tries.",
        "",
        "Frames are 1/50 s (20 ms). Frame 0 is when you start aiming, just before",
        "the kicker will take a press (once the players stand still). 'Late start'",
        "retries the recipe that many frames later; one that still scores late is",
        "one a human can hit.",
        "",
    ]
    if not ranked:
        lines.append("No recipe scored. Try other --aims or longer --lengths.")
    for n, r in enumerate(ranked, 1):
        o = results[r.recipe.key()][1]
        late = [
            f"{w}: {'goal' if results[k][1].goal else results[k][1].result}"
            for w in waits
            if (k := replace(r.recipe, wait=w).key()) in results
        ]
        lines += [
            f"## {n}. {r.recipe.key()}",
            "",
            f"- {'Clean: no opponent touched it.' if r.clean else f'Touched by {o.touches}.'}"
            f" Highest point {o.max_lift} pitch units above its shadow;"
            f" in the net {o.ended_at - o.kicked_at} frames after the kick,"
            f" {abs(o.last_x - setup.geo.goal_centre_x)} units from the goal centre.",
            f"- Neighbours (one step more or less on hold, pause, aftertouch or gap) that also"
            f" score: {r.neighbours_scoring} of {r.neighbours_tried}.",
            f"- Late start: {', '.join(late) if late else 'not tried'}.",
            "",
            *[f"    {line}" for line in kl.describe(r.recipe, setup.attack_up)],
            "",
        ]
    path.write_text("\n".join(lines) + "\n")


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    state = state_path(args.state)
    if not state.is_file():
        raise SystemExit(f"{state} not found; make it with scripts/save_state.py")
    aims = kl.parse_dirs(args.aims, allow_none=False)
    afters = kl.parse_dirs(args.afters, allow_none=True)
    holds, delays, lengths = (kl.parse_list(x) for x in (args.holds, args.delays, args.lengths))
    waits = kl.parse_list(args.waits)
    passes = kl.parse_dirs(args.passes, allow_none=True)
    gaps = kl.parse_list(args.gaps)
    recipes = kl.grid(aims, holds, afters, delays, lengths, args.pre_aim, passes, gaps)
    axes = {"hold": holds, "delay": delays, "length": lengths, "gap": gaps}

    session = args.resume or time.strftime("%Y%m%d-%H%M%S")
    folder = RUNS / session
    folder.mkdir(parents=True, exist_ok=True)
    meta_path = folder / "meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}

    ram_map: RamMap = load_ram_map(args.ram_map)
    if ram_map.player_base is None:
        raise SystemExit("RAM map has no player table base")
    geo = kl.Geometry(ram_map.player_base, ram_map.player_record_size)
    fields = ram_map.select(list(WATCH))
    entries = [WatchEntry(f.name, f.addr, f.type, f.ptr) for f in fields]
    watch = write_watch(entries, folder / "watch.txt")

    proc: subprocess.Popen[bytes] | None = None

    def alive() -> bool:
        return proc is None or proc.poll() is None

    if not args.attach:
        cfg = LaunchConfig(
            fs_uae=args.fs_uae, config=args.config, shell_port=args.port, print_every=0
        )
        proc = launch(cfg)
        wait_for_port(args.port, args.host, is_alive=lambda: proc.poll() is None)

    with LuaShell.connect(args.host, args.port) as shell:
        client = BridgeClient(shell)
        client.load_bridge(sm.BRIDGE_LUA)
        client.load_watch(watch, entries)
        warp = not args.no_warp
        if warp:
            client.toggle_warp()
        try:
            first = look(client, state)
            side = kl.our_side(first)
            block = ram_map.get(f"team_{side}.opposing_team_ptr").addr
            if not kl.our_kick_off(first, block):
                ours = state.with_name(f"{state.stem}_ours{state.suffix}")
                if not ours.is_file():
                    make_our_kick_off(client, state, ours, block, alive)
                state = ours
                first = look(client, state)
                if not kl.our_kick_off(first, block):
                    raise SystemExit(f"{state} is not our kick-off either; delete it and rerun.")
                print(f"Using {state.name}, where we kick off.")
            setup = Setup(state, geo, side, kl.attacks_up(first, side), 0)
            print(f"Port 1 is team {side}, attacking {'up' if setup.attack_up else 'down'}.")
            lead_in = args.lead_in if args.lead_in is not None else meta.get("lead_in")
            if lead_in is None:
                print("Finding when the kicker first accepts fire...")
                lead_in = find_lead_in(client, setup, args.pre_aim)
            setup = replace(setup, lead_in=int(lead_in))
            print(f"Recipes start {setup.lead_in} frames after the restore.")
            meta.update(state=str(state), side=side, attack_up=setup.attack_up, lead_in=lead_in)
            meta_path.write_text(json.dumps(meta, indent=2) + "\n")

            results = load_results(folder / "results.csv")
            out = ResultsFile(folder / "results.csv")
            try:
                sweep(client, setup, recipes, results, out, folder / "paths", args.limit, "Sweep")
                best = kl.rank(grid_only(results), axes)[: args.top]
                late = [replace(r.recipe, wait=w) for r in best for w in waits]
                sweep(client, setup, late, results, out, folder / "paths", None, "Late starts")
            finally:
                out.close()
            ranked = kl.rank(grid_only(results), axes)[: args.top]
            report = folder / "recipes.md"
            write_report(report, setup, ranked, results, waits)
            print(f"Done. Best recipes in {report}")
        finally:
            if warp:
                client.toggle_warp()
            client.release()
    if proc is not None:
        if args.exit:
            proc.terminate()
            proc.wait(timeout=10)
        else:
            print("FS-UAE stays open; close it when done.")
            proc.wait()
    return 0


if __name__ == "__main__":
    sys.exit(main())
