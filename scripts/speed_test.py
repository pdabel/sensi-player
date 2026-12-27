"""Measure how fast the game can be played for training, on this machine.

    python scripts/speed_test.py --fs-uae ~/fs-uae/fs-uae

It needs the save state states/kickoff.uss (scripts/save_state.py) and takes
about five minutes. Leave the machine alone meanwhile. It measures:

1. the Lua shell link the bots use, at full speed: how long one look at the
   game plus one stick change takes, and how many frames go by meanwhile;
2. ``SensiEnv`` (the emulator waits for each decision) with 1, 2, 4 and 8
   emulators at once, playing random moves, in fast and in exact timing;
3. whether Gymnasium's own environment checker accepts ``SensiEnv``.

Before timing a mode it plays 600 random moves from the same seed and checks
that the match gets going: a mode in which nobody kicks off is fast for nothing
(that happened with fast timing, 27 Dec 2026). Fast timing turns off cycle-exact
emulation of the A500 and needs a save state of its own; the first run makes
states/kickoff_fast.uss from kickoff.uss. To try other UAE options, name them:

    python scripts/speed_test.py --timing "a=cycle_exact memory" --modes a --instances 1

Results are printed and saved to runs/speed/<time>.json. The time to
train is the game's share only: the learner's own work comes on top.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import gymnasium as gym
from gymnasium.utils.env_checker import check_env

from sensi_player.bridge.client import BridgeClient
from sensi_player.bridge.fast_state import fast_state_path, make_fast_state
from sensi_player.bridge.joystick import Joystick
from sensi_player.bridge.launcher import REPO_ROOT, LaunchConfig, launch, wait_for_port
from sensi_player.bridge.lua_shell import DEFAULT_PORT, LuaShell
from sensi_player.bridge.states import state_path
from sensi_player.bridge.stepper import FAST_CONFIG
from sensi_player.bridge.watch import write_watch
from sensi_player.env.sensi_env import MARKER_FIELD, EnvConfig, SensiEnv, make_env, watch_entries
from sensi_player.game.ram_map import load_ram_map
from sensi_player.game.restarts import PLAY_PHASE

PAL_HZ = 50
BRIDGE_LUA = REPO_ROOT / "emulator" / "sensi_bridge.lua"
OUT_DIR = REPO_ROOT / "runs" / "speed"
TRAINING_DECISIONS = (10_000_000, 50_000_000)  # the design doc's guess for a competent player
PLAY_STEPS = 600  # 48 s of game time; in exact timing the ball is long in play by then
TIMING = {"fast": FAST_CONFIG, "exact": "cycle_exact true gfx_framerate 1"}
QUIET = {"lua_shell": "0", "warp_mode": "1", "console_debugger": "0"}


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--fs-uae", type=Path, default=Path("fs-uae"), help="patched fs-uae binary")
    p.add_argument("--config", type=Path, default=REPO_ROOT / "configs" / "sensi.fs-uae")
    p.add_argument("--state", default="kickoff", help="save state to start every episode from")
    p.add_argument("--instances", type=int, nargs="+", default=[1, 2, 4, 8])
    p.add_argument("--seconds", type=float, default=20.0, help="how long to time each setting")
    p.add_argument("--modes", nargs="+", default=["exact", "fast"])
    p.add_argument(
        "--timing",
        action="append",
        default=[],
        metavar="NAME=OPTIONS",
        help="another mode: UAE options as 'name value name value'; may be repeated",
    )
    p.add_argument("--show", action="store_true", help="show the emulator windows")
    p.add_argument("--skip-shell", action="store_true", help="leave out the Lua shell link")
    p.add_argument("--skip-check", action="store_true", help="leave out the environment checker")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = p.parse_args(argv)
    args.timings = dict(TIMING)
    for text in args.timing:
        name, _, options = text.partition("=")
        args.timings[name] = options
    if unknown := [m for m in args.modes if m not in args.timings]:
        p.error(f"unknown modes: {', '.join(unknown)}")
    return args


def launch_config(args: argparse.Namespace, mode: str, name: str) -> LaunchConfig:
    """Full speed, no sound, output to a log file so the results stay readable."""
    return LaunchConfig(
        fs_uae=args.fs_uae,
        config=args.config,
        shell_port=args.port,
        print_every=0,
        log_file=OUT_DIR / f"{name}.log",
        extra_options={
            **QUIET,
            "window_hidden": "0" if args.show else "1",
        },
        step_config=args.timings[mode],
    )


def state_for(args: argparse.Namespace, mode: str, state: Path) -> Path:
    """The save state for a mode; fast timing needs its own copy, made on first use."""
    if "cycle_exact true" in args.timings[mode]:
        return state
    fast = fast_state_path(state)
    if not fast.is_file():
        ram = load_ram_map()
        marker = ram.get(MARKER_FIELD).addr
        make_fast_state(launch_config(args, mode, "convert"), state, watch_entries(ram), marker)
        print(f"Made {fast} for fast timing")
    return fast


def rate_line(decisions_per_s: float, frames_per_step: int) -> str:
    times_real = decisions_per_s * frames_per_step / PAL_HZ
    days = ", ".join(
        f"{n // 1_000_000}M in {n / decisions_per_s / 86400:.1f} days" for n in TRAINING_DECISIONS
    )
    return f"{decisions_per_s:7.0f} decisions/s  {times_real:6.1f}x real time  {days}"


def time_shell(args: argparse.Namespace, state: Path, seconds: float) -> dict[str, float]:
    """The bots' link: look at the game and set the stick, over the Lua shell, at full speed."""
    entries = watch_entries(load_ram_map())
    watch = write_watch(entries, OUT_DIR / "shell_watch.txt")
    cfg = launch_config(args, "fast", "shell")
    cfg = replace(cfg, extra_options={**cfg.extra_options, "lua_shell": "1"})
    proc = launch(cfg)
    try:
        wait_for_port(args.port, is_alive=lambda: proc.poll() is None)
        with LuaShell.connect(port=args.port) as shell:
            client = BridgeClient(shell)
            client.load_bridge(BRIDGE_LUA)
            client.load_watch(watch, entries)
            client.load_state(state)
            client.wait_frames(5)
            trips: list[float] = []
            first = last = client.frame()
            gaps: list[int] = []
            start = now = time.perf_counter()
            while now - start < seconds:
                client.set_joystick(Joystick(up=len(trips) % 2 == 0))
                sample = client.snapshot()
                then, now = now, time.perf_counter()
                trips.append((now - then) * 1000)
                if sample is not None:
                    gaps.append(sample.frame - last)
                    last = sample.frame
            return {
                "round_trip_ms_median": statistics.median(trips),
                "round_trip_ms_worst": max(trips),
                "frames_per_look_median": statistics.median(gaps),
                "frames_per_look_worst": max(gaps),
                "emulator_fps": (last - first) / (now - start),
            }
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def time_envs(
    env_fns: Sequence[Callable[[], SensiEnv]],
    seconds: float,
    clock: Callable[[], float] = time.perf_counter,
) -> dict[str, float]:
    """Random play in several environments in step, each in its own process.

    This is how PPO collects its experience: every round waits for the slowest.
    Episodes that end restart inside the timed part, as they will in training.
    """
    envs = gym.vector.AsyncVectorEnv(list(env_fns))
    try:
        envs.action_space.seed(0)
        envs.reset(seed=0)
        rounds = episodes = 0
        start = now = clock()
        while now - start < seconds:
            _, _, terminated, truncated, _ = envs.step(envs.action_space.sample())
            episodes += int((terminated | truncated).sum())
            rounds += 1
            now = clock()
        return {
            "decisions_per_s": rounds * len(env_fns) / (now - start),
            "episodes": episodes,
        }
    finally:
        envs.close()


def play_check(env: SensiEnv, steps: int = PLAY_STEPS) -> dict[str, Any]:
    """Random moves from a fixed seed: does a match get going, and which one?

    ``ball`` lists where the ball was, so two timing modes can be compared.
    """
    env.reset(seed=1)
    env.action_space.seed(1)
    ball: list[tuple[float, float]] = []
    phases: set[int] = set()
    for _ in range(steps):
        _, _, terminated, truncated, info = env.step(env.action_space.sample())
        if env.view is None:
            raise RuntimeError(f"the emulator was lost: {info}")
        ball.append((env.view.ball.x, env.view.ball.y))
        phases.add(env.view.phase)
        if terminated or truncated:
            break
    assert env.view is not None
    return {
        "plays": PLAY_PHASE in phases and len(set(ball)) > 10,
        "steps": len(ball),
        "minute": env.view.minute,
        "score": [env.view.score_us, env.view.score_them],
        "phases": sorted(phases),
        "ball": ball,
    }


def first_difference(a: Sequence[object], b: Sequence[object]) -> int | None:
    """The first step at which two runs differ, or None if one is the start of the other."""
    return next((i for i, (p, q) in enumerate(zip(a, b, strict=False)) if p != q), None)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    state = state_path(args.state)
    if not state.is_file():
        raise SystemExit(f"{state} not found. Make it once with scripts/save_state.py.")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    results: dict[str, Any] = {
        "machine": platform.platform(),
        "processor": platform.processor(),
        "cores": os.cpu_count(),
        "seconds": args.seconds,
        "play": {},
        "env": [],
    }
    out = OUT_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    print(f"{results['machine']}, {results['cores']} cores")

    if not args.skip_shell:
        shell = time_shell(args, state, min(args.seconds, 10.0))
        results["shell"] = shell
        print(
            f"Lua shell link: {shell['round_trip_ms_median']:.1f} ms a look "
            f"(worst {shell['round_trip_ms_worst']:.0f}), during which the game ran "
            f"{shell['frames_per_look_median']:.0f} frames (worst "
            f"{shell['frames_per_look_worst']:.0f}); emulator at {shell['emulator_fps']:.0f} fps"
        )

    config = EnvConfig()

    states = {mode: state_for(args, mode, state) for mode in args.modes}

    def maker(mode: str, i: int) -> Callable[[], SensiEnv]:
        launching = launch_config(args, mode, f"{mode}{i}")
        return partial(make_env, launching, [states[mode]], None, config)

    reference: list[object] | None = None
    checked = args.skip_check
    for mode in args.modes:
        env = maker(mode, 0)()
        try:
            played = play_check(env)
            if not checked and played["plays"]:
                check_env(env, skip_render_check=True)
                checked = True
                results["env_checker"] = "passed"
                print("Gymnasium's environment checker: passed")
        finally:
            env.close()
        ball = played.pop("ball")
        if reference is None:
            reference = ball
        else:
            played["differs_from_first_mode_at_step"] = first_difference(reference, ball)
        results["play"][mode] = {"options": args.timings[mode], **played}
        out.write_text(json.dumps(results, indent=2))
        print(f"{mode}: {'plays' if played['plays'] else 'STUCK, NOT TIMED'} {played}", flush=True)
        if not played["plays"]:
            continue
        for count in args.instances:
            timing = time_envs([maker(mode, i) for i in range(count)], args.seconds)
            results["env"].append({"mode": mode, "instances": count, **timing})
            rate = rate_line(timing["decisions_per_s"], config.frames_per_step)
            print(f"{mode:>5}, {count} at once: {rate}", flush=True)
            out.write_text(json.dumps(results, indent=2))

    out.write_text(json.dumps(results, indent=2))
    print(f"Saved {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
