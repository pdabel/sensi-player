"""Everything the bot has learned so far, and saving it so no crash can spoil it.

A save holds the networks, the optimiser's averages, the random generator and
the counters, so a resumed run goes on exactly as if it had never stopped. The
one thing not kept is the play since the last update: a few seconds' worth.
"""

from __future__ import annotations

import json
import os
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from sensi_player.env.actions import ACTION_COUNT
from sensi_player.env.observation import FEATURE_NAMES
from sensi_player.train.network import Policy
from sensi_player.train.ppo import Adam, LossParts, PpoConfig, Rollout, update

FORMAT = 1
LATEST = "latest.npz"
PREVIOUS = "previous.npz"  # the save before, in case the last one cannot be read


@dataclass
class Progress:
    decisions: int = 0
    updates: int = 0
    episodes: int = 0
    goals: int = 0
    seconds: float = 0.0  # spent training, over all sittings
    opponents: int = 0  # how many it has worked up to, in a lesson that adds them


@dataclass
class Learner:
    lesson: str
    config: PpoConfig
    policy: Policy
    adam: Adam
    rng: np.random.Generator
    progress: Progress = field(default_factory=Progress)

    @classmethod
    def new(cls, lesson: str, config: PpoConfig | None = None, seed: int = 0) -> Learner:
        config = config or PpoConfig()
        rng = np.random.default_rng(seed)
        policy = Policy(len(FEATURE_NAMES), ACTION_COUNT, config.hidden, rng)
        return cls(lesson, config, policy, Adam(policy.params), rng)

    def for_lesson(self, lesson: str, seed: int = 0) -> Learner:
        """A learner for another lesson that starts with what this one can do.

        The optimiser starts afresh: its averages describe the old lesson's rewards.
        """
        pupil = Learner.new(lesson, self.config, seed)
        for param, known in zip(pupil.policy.params, self.policy.params, strict=True):
            param[...] = known
        return pupil

    def learn(self, rollout: Rollout) -> LossParts:
        parts = update(self.policy, self.adam, rollout, self.config, self.rng)
        self.progress.decisions += rollout.rewards.size
        self.progress.updates += 1
        return parts

    def save(self, path: Path) -> None:
        """Write ``path`` so that a power cut leaves either the old file or the new one."""
        meta = {
            "format": FORMAT,
            "lesson": self.lesson,
            "config": asdict(self.config),
            "progress": asdict(self.progress),
            "adam_steps": self.adam.steps,
            "rng": self.rng.bit_generator.state,
            "features": FEATURE_NAMES,
        }
        arrays: dict[str, Any] = {"meta": np.array(json.dumps(meta))}
        for name, group in self._groups().items():
            arrays |= {f"{name}{i}": a for i, a in enumerate(group)}
        path.parent.mkdir(parents=True, exist_ok=True)
        half_written = path.with_name(path.name + ".tmp")
        with half_written.open("wb") as f:
            np.savez(f, **arrays)
            f.flush()
            os.fsync(f.fileno())
        half_written.replace(path)

    @classmethod
    def load(cls, path: Path) -> Learner:
        with np.load(path, allow_pickle=False) as data:
            meta = json.loads(str(data["meta"]))
            if meta["format"] != FORMAT:
                raise ValueError(f"{path} was saved in format {meta['format']}, not {FORMAT}")
            if tuple(meta["features"]) != FEATURE_NAMES:
                raise ValueError(f"{path} was trained on other observations than today's")
            config = PpoConfig(**{**meta["config"], "hidden": tuple(meta["config"]["hidden"])})
            learner = cls.new(meta["lesson"], config)
            for name, group in learner._groups().items():
                for i, a in enumerate(group):
                    a[...] = data[f"{name}{i}"]
        learner.adam.steps = meta["adam_steps"]
        learner.rng.bit_generator.state = meta["rng"]
        learner.progress = Progress(**meta["progress"])
        return learner

    def _groups(self) -> dict[str, list[Any]]:
        return {"param": self.policy.params, "first": self.adam.first, "second": self.adam.second}


def save_latest(learner: Learner, folder: Path) -> None:
    """Save to ``latest.npz``, keeping the one before as ``previous.npz``."""
    latest = folder / LATEST
    if latest.exists():
        latest.replace(folder / PREVIOUS)
    learner.save(latest)


def load_latest(folder: Path) -> Learner | None:
    """The newest save that can be read; None if there is none at all."""
    broken: Exception | None = None
    for name in (LATEST, PREVIOUS):
        path = folder / name
        if not path.exists():
            continue
        try:
            return Learner.load(path)
        except (OSError, EOFError, KeyError, zipfile.BadZipFile) as exc:
            broken = exc
    if broken is not None:
        # Starting afresh here would quietly throw a night's work away.
        raise RuntimeError(f"no save in {folder} can be read") from broken
    return None
