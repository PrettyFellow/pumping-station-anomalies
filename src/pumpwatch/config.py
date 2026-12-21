"""Pipeline configuration: one YAML file, a few environment overrides."""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_FILE = REPO_ROOT / "config" / "pipeline.yml"


@dataclass(frozen=True)
class Paths:
    root: Path
    landing: Path
    bronze: Path
    silver: Path
    quarantine: Path
    warehouse: Path
    reports: Path


@dataclass(frozen=True)
class Config:
    start: date
    end: date
    timezone: str
    paths: Paths
    sources: dict
    synthetic: dict

    @property
    def years(self) -> list[int]:
        return list(range(self.start.year, self.end.year + 1))


def _resolve(p: str) -> Path:
    path = Path(p)
    return path if path.is_absolute() else REPO_ROOT / path


def load_config(path: Path = CONFIG_FILE, start: str | None = None,
                end: str | None = None) -> Config:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    p = {k: _resolve(v) for k, v in raw["paths"].items()}
    data_dir = os.environ.get("PUMPWATCH_DATA_DIR")
    if data_dir:
        # Move every data path under the override, keep reports in the repo.
        root = Path(data_dir)
        for key in ("landing", "bronze", "silver", "quarantine", "warehouse"):
            p[key] = root / p[key].relative_to(p["root"])
        p["root"] = root
    period = raw["period"]
    return Config(
        start=date.fromisoformat(start or period["start"]),
        end=date.fromisoformat(end or period["end"]),
        timezone=raw["timezone"],
        paths=Paths(**p),
        sources=raw["sources"],
        synthetic=raw["synthetic"],
    )
