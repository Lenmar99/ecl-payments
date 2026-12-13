"""Load seed YAML files and fingerprint them."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

SEED_DIR = Path(__file__).resolve().parent.parent / "seed"


@dataclass(frozen=True)
class SeedConfig:
    generator: dict[str, Any]
    targets: dict[str, Any]
    model_parameters: dict[str, Any]
    macro: dict[str, Any]

    @property
    def seed(self) -> int:
        return int(self.generator["seed"])

    def hash(self) -> str:
        blob = json.dumps(
            [self.generator, self.targets, self.model_parameters, self.macro],
            sort_keys=True,
            default=str,
        )
        return hashlib.sha256(blob.encode()).hexdigest()[:16]


class _Loader(yaml.SafeLoader):
    """SafeLoader that also reads exponent floats such as 803.8e9 (YAML 1.2 style)."""


_Loader.add_implicit_resolver(
    "tag:yaml.org,2002:float",
    re.compile(r"^[-+]?(?:[0-9][0-9_]*)(?:\.[0-9_]*)?[eE][-+]?[0-9]+$"),
    list("-+0123456789"),
)


def _load(path: Path) -> dict[str, Any]:
    with path.open() as f:
        data: dict[str, Any] = yaml.load(f, Loader=_Loader)  # noqa: S506 (SafeLoader subclass)
    return data


def load_config(seed_dir: Path = SEED_DIR) -> SeedConfig:
    return SeedConfig(
        generator=_load(seed_dir / "generator.yaml"),
        targets=_load(seed_dir / "calibration_targets.yaml"),
        model_parameters=_load(seed_dir / "model_parameters.yaml"),
        macro=_load(seed_dir / "macro_scenarios.yaml"),
    )
