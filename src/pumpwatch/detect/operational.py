"""Operational anomaly detectors on the daily facts of the star schema.

Each detector is deliberately simple and explainable to an operations engineer:
a physical indicator, a robust baseline, a threshold and a minimum duration.

Baseline: median and MAD of a trailing window that ends two weeks before the scored day
(so a slow drift is not compared with itself), built only from days that were NOT flagged
(so a long incident never becomes the new normal). Labels come from the physics of each
indicator, never from the ground truth, which is only used afterwards to score the result.
"""
from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd

BASELINE_DAYS = 90       # trailing window for the baseline...
BASELINE_LAG = 14        # ...ending this many days before the day being scored
MIN_BASELINE_POINTS = 14


def robust_z(x: pd.Series, flag: Callable[[float, float, float, float], bool],
             smooth: int = 3, mad_floor_rel: float = 0.01,
             baseline_on_smoothed: bool = False) -> pd.DataFrame:
    """Score each day of x (daily index, NaN allowed) against a clean lagged baseline.

    flag(value, baseline, z, rel) decides if a day is anomalous; flagged days are then
    excluded from every later baseline. baseline_on_smoothed compares the smoothed value
    with the spread of smoothed values (for slow, noisy indicators such as night flow).
    """
    s = x.rolling(smooth, min_periods=1).median().to_numpy()
    raw = s.copy() if baseline_on_smoothed else x.to_numpy(dtype=float)
    n = len(x)
    out = np.full((n, 4), np.nan)
    flagged = np.zeros(n, dtype=bool)
    for i in range(n):
        lo, hi = max(0, i - BASELINE_LAG - BASELINE_DAYS), i - BASELINE_LAG
        if hi <= lo or np.isnan(s[i]):
            continue
        w = raw[lo:hi][~flagged[lo:hi]]
        w = w[~np.isnan(w)]
        if len(w) < MIN_BASELINE_POINTS:
            continue
        med = np.median(w)
        scale = max(1.4826 * np.median(np.abs(w - med)), mad_floor_rel * abs(med), 1e-9)
        z = (s[i] - med) / scale
        rel = (s[i] - med) / abs(med) if med else np.nan
        out[i] = (s[i], med, z, rel)
        flagged[i] = bool(flag(s[i], med, z, rel))
    df = pd.DataFrame(out, index=x.index, columns=["value", "baseline", "z", "rel"])
    df["flag"] = flagged
    return df


def to_events(flags: pd.Series, min_days: int, max_gap: int = 2) -> list[tuple]:
    """Runs of True days (gaps up to max_gap bridged) lasting >= min_days -> (start, end)."""
    days = sorted(flags[flags.fillna(False).astype(bool)].index)
    events, start, prev = [], None, None
    for d in days:
        if start is None:
            start = prev = d
        elif (d - prev).days <= max_gap + 1:
            prev = d
        else:
            events.append((start, prev))
            start = prev = d
    if start is not None:
        events.append((start, prev))
    return [(a, b) for a, b in events if (b - a).days + 1 >= min_days]


def _event_rows(station: str, pump: str | None, kind: str, detector: str,
                scored: pd.DataFrame, flags: pd.Series, min_days: int, evidence: str,
                max_gap: int = 2) -> list:
    rows = []
    for a, b in to_events(flags, min_days, max_gap):
        w = scored.loc[a:b]
        rel = float(np.nanmean(w["rel"])) if w["rel"].notna().any() else 0.0
        rows.append({
            "station_code": station, "pump_code": pump, "anomaly_type": kind,
            "detector": detector, "start_date": a.date(), "end_date": b.date(),
            "days": (b - a).days + 1,
            "max_z": float(np.nanmax(np.abs(w["z"]))) if w["z"].notna().any() else 0.0,
            "mean_rel_change": rel,
            "evidence": evidence.format(rel=100 * rel),
        })
    return rows


def detect_station(st: str, daily: pd.DataFrame, pumps: pd.DataFrame) -> tuple[list, pd.DataFrame]:
    """All detectors for one station. Returns (events, daily score table)."""
    d = daily.set_index("local_date").sort_index().asfreq("D")
    events: list = []
    scores = pd.DataFrame(index=d.index)

    # --- leak: night consumption relative to the day's mean (temperature-neutral) -----------
    night_ratio = d["avg_night_demand_m3h"] / (d["demand_m3"] / 24)
    sc = robust_z(night_ratio, lambda v, b, z, r: z > 4 and r > 0.08, smooth=7,
                  baseline_on_smoothed=True)
    scores["leak_z"] = sc["z"]
    events += _event_rows(st, None, "leak", "night_flow_ratio", sc, sc["flag"], 7,
                          "night/day demand ratio {rel:+.0f}% vs baseline")

    # --- scheduling fault: ponta energy pumped while the tank was not low (weekdays) ---------
    weekday = pd.Series(d.index.dayofweek < 5, index=d.index)
    avoid = d["avoidable_ponta_share"].fillna(0).where(weekday)
    sc = robust_z(avoid.dropna(), lambda v, b, z, r: v - b > 0.04, smooth=3,
                  mad_floor_rel=1.0).reindex(d.index)
    scores["ponta_z"] = sc["z"]
    events += _event_rows(st, None, "scheduling_fault", "avoidable_ponta_share", sc, sc["flag"],
                          3, "avoidable ponta energy {rel:+.0f}% vs baseline", max_gap=3)

    # --- capacitor bank: reactive / active energy on the utility meter --------------------------
    sc = robust_z(d["grid_tan_phi"], lambda v, b, z, r: z > 6 and v > 0.3, smooth=1)
    scores["tanphi_z"] = sc["z"]
    events += _event_rows(st, None, "capacitor_bank_failure", "tan_phi", sc, sc["flag"], 2,
                          "tan(phi) {rel:+.0f}% vs baseline, above the 0.3 free allowance")

    # --- datalogger power vs utility meter ----------------------------------------------------
    sc = robust_z(d["logger_to_grid_ratio"], lambda v, b, z, r: abs(z) > 6 and abs(r) > 0.08,
                  smooth=1)
    scores["logger_grid_z"] = sc["z"]
    events += _event_rows(st, None, "power_meter_scaling", "logger_vs_meter", sc, sc["flag"], 3,
                          "datalogger energy {rel:+.0f}% vs utility meter baseline")

    # --- frozen flow sensor ---------------------------------------------------------------------
    flat = d["flat_flow_intervals"].fillna(0)
    sc = pd.DataFrame({"z": flat, "rel": flat / 96, "value": flat}, index=d.index)
    events += _event_rows(st, None, "sensor_flatline", "flat_flow", sc, flat >= 4, 1,
                          "flow reading frozen while pumps run", max_gap=0)

    # --- per pump ------------------------------------------------------------------------------
    pump_flags, pump_scored = {}, {}
    for pump, g in pumps.groupby("pump_code"):
        p = g.set_index("local_date").sort_index().asfreq("D")
        # specific energy (kWh/m3) when the pump runs alone, and its head
        se = p["alone_specific_energy_kwh_m3"].where(p["alone_hours"] >= 1)
        sc_se = robust_z(se.dropna(), lambda v, b, z, r: z > 4 and r > 0.04,
                         smooth=5).reindex(p.index).ffill(limit=3)
        pr = p["alone_avg_pressure_bar"].where(p["alone_hours"] >= 1)
        sc_pr = robust_z(pr.dropna(), lambda v, b, z, r: False, smooth=5
                         ).reindex(p.index).ffill(limit=3)
        scores[f"se_z_{pump}"] = sc_se["z"]
        pump_flags[pump] = sc_se["flag"].fillna(False).astype(bool)
        pump_scored[pump] = (sc_se, sc_pr)

        # out of service: zero run hours for 4+ days in a row while the station keeps pumping
        # (duty rotation alone never leaves a pump idle that long)
        idle = (p["run_hours"].fillna(0) == 0) & (d["pump_run_hours"].reindex(p.index) > 2)
        run_id = (idle != idle.shift()).cumsum()
        run_len = idle.groupby(run_id).transform("size")
        usual = p["run_hours"].shift(BASELINE_LAG).rolling(BASELINE_DAYS, min_periods=14).mean()
        flags = idle & (run_len >= 4) & (usual > 1)
        sc = pd.DataFrame({"z": usual.fillna(0), "rel": -1.0, "value": p["run_hours"]},
                          index=p.index)
        events += _event_rows(st, pump, "pump_unavailable", "pump_idle", sc, flags, 4,
                              "pump idle for days while the station pumps", max_gap=1)

    flagged = pd.DataFrame(pump_flags).fillna(False)
    if flagged.shape[1] > 1:
        # every pump looks worse at once -> the flow meter is reading low, not the pumps
        all_pumps = flagged.rolling(7, min_periods=1).max().astype(bool).all(axis=1)
        for pump, (sc_se, sc_pr) in pump_scored.items():
            own = flagged[pump] & ~all_pumps & (sc_pr["rel"] < -0.01)
            events += _event_rows(st, pump, "pump_degradation", "pump_specific_energy", sc_se,
                                  own, 7, "specific energy {rel:+.0f}% with falling head",
                                  max_gap=10)
        first = next(iter(pump_scored.values()))[0]
        events += _event_rows(st, None, "flow_sensor_drift", "all_pumps_specific_energy", first,
                              all_pumps & flagged.any(axis=1), 7,
                              "all pumps {rel:+.0f}% kWh/m3 at once: flow meter reading low",
                              max_gap=6)
    scores.insert(0, "station_code", st)
    return events, scores.reset_index()
