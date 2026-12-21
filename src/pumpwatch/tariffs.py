"""ERSE weekly time-of-use cycle (ciclo semanal) for Portuguese medium-voltage supplies.

The schedule lives in one place, the dbt seed `erse_weekly_cycle.csv`, so the synthetic
generator (Python) and the warehouse (SQL) classify every quarter hour the same way.

Periods: P = ponta (peak), C = cheias (shoulder), VN = vazio normal (off-peak),
SV = super vazio (super off-peak). Summer schedule applies while legal summer time is in force.
Public holidays follow their weekday, as in the weekly cycle.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np
import pandas as pd

from pumpwatch.config import REPO_ROOT

SEED = REPO_ROOT / "dbt" / "seeds" / "erse_weekly_cycle.csv"
PERIODS = ["P", "C", "VN", "SV"]


@lru_cache(maxsize=1)
def _lookup() -> dict[tuple[str, str], np.ndarray]:
    """(season, day_type) -> array of 96 period codes, one per quarter hour."""
    df = pd.read_csv(SEED, dtype=str)
    out: dict[tuple[str, str], np.ndarray] = {}
    for (season, day_type), g in df.groupby(["season", "day_type"]):
        slots = np.empty(96, dtype=object)
        for row in g.itertuples():
            h0, m0 = map(int, row.start_time.split(":"))
            h1, m1 = map(int, row.end_time.split(":"))
            # quarter-hour slots; 09:15 and 12:15 boundaries fall on slot edges
            a, b = (h0 * 60 + m0) // 15, (h1 * 60 + m1) // 15
            slots[a:b] = row.tariff_period_code
        assert not any(s is None for s in slots), (season, day_type)
        out[(season, day_type)] = slots
    return out


def day_type(local: pd.DatetimeIndex) -> np.ndarray:
    dow = local.day_of_week
    return np.where(dow == 5, "saturday", np.where(dow == 6, "sunday", "weekday"))


def season(local: pd.DatetimeIndex) -> np.ndarray:
    """summer while DST is in force (UTC offset +1h in Lisbon)."""
    offsets = np.array([ts.utcoffset().total_seconds() for ts in local])
    return np.where(offsets > 0, "summer", "winter")


def classify(local: pd.DatetimeIndex) -> np.ndarray:
    """Tariff period for each tz-aware local timestamp (start of interval)."""
    table = _lookup()
    seasons, dtypes = season(local), day_type(local)
    slot = (local.hour * 60 + local.minute) // 15
    out = np.empty(len(local), dtype=object)
    for key, slots in table.items():
        mask = (seasons == key[0]) & (dtypes == key[1])
        out[mask] = slots[slot[mask]]
    return out
