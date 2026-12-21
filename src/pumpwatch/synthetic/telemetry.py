"""Physics-based simulation of each pumping station, then the datalogger and grid meter views.

SYNTHETIC DATA. Real public inputs drive it (Open-Meteo temperature, the ERSE tariff cycle),
but the flows, pressures, powers and every anomaly are simulated, with ground truth kept.

Model per station, at a 5-minute step:
  town demand  d(t)  = mean x diurnal profile x temperature effect x AR(1) noise (+ leak)
  pumps        H(Q)  = H0 - kp * q^2 per pump, parallel pumps share the head
  system       H     = static head + tank level + r * Q^2
  power        P     = rho g Q H / (eta_pump(q) * eta_motor)
  tank         dh/dt = (Q - d) / area, pumps switch on level setpoints that depend on the
                       tariff period (fill in vazio, avoid ponta), like a real PLC.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from pumpwatch.synthetic.stations import INCIDENTS, Incident, Station
from pumpwatch.tariffs import classify

STEP_MIN = 5
ETA_MOTOR = 0.93
TZ = "Europe/Lisbon"

# Share of daily mean demand per local hour (weekdays). Weekends shift later and flatter.
DIURNAL = np.array([0.55, 0.45, 0.40, 0.38, 0.40, 0.55, 0.85, 1.35, 1.55, 1.40, 1.20, 1.15,
                    1.20, 1.15, 1.00, 0.95, 1.00, 1.15, 1.30, 1.45, 1.40, 1.15, 0.90, 0.70])
DIURNAL = DIURNAL / DIURNAL.mean()
DIURNAL_WEEKEND = np.roll(DIURNAL, 1) * 0.85 + 0.15
DIURNAL_WEEKEND = DIURNAL_WEEKEND / DIURNAL_WEEKEND.mean()

# Tank level setpoints (start, stop) in metres per tariff period: fill when energy is cheap.
SETPOINTS = {"P": (1.3, 2.2), "C": (2.6, 3.8), "VN": (3.6, 4.7), "SV": (4.2, 4.8)}
SETPOINTS_FAULT = {p: (3.6, 4.6) for p in SETPOINTS}   # PLC lost its tariff schedule: keeps
                                                      # the tank full at any hour
LEVEL_MIN, LEVEL_MAX = 0.3, 5.0


@dataclass
class SimResult:
    frame: pd.DataFrame          # true + measured values at 5-minute steps (UTC)


def _temperature(weather_file: Path | None, index: pd.DatetimeIndex, lat: float) -> np.ndarray:
    """Hourly air temperature from Open-Meteo, interpolated; a seasonal curve as fallback."""
    if weather_file and weather_file.exists():
        raw = json.loads(weather_file.read_text(encoding="utf-8"))["hourly"]
        s = pd.Series(raw["temperature_2m"],
                      index=pd.to_datetime(raw["time"]).tz_localize("UTC"), dtype=float)
        s = s.reindex(s.index.union(index)).interpolate(limit_direction="both")
        return s.reindex(index).to_numpy()
    doy = index.dayofyear.to_numpy()
    hour = index.hour.to_numpy()
    return 16 + 8 * np.sin(2 * np.pi * (doy - 110) / 365) + 6 * np.sin(2 * np.pi * (hour - 9) / 24)


def _active(inc: Incident, local_dates: np.ndarray) -> np.ndarray:
    return (local_dates >= np.datetime64(inc.start)) & (local_dates <= np.datetime64(inc.end))


def _progress(inc: Incident, local_dates: np.ndarray) -> np.ndarray:
    """0 -> 1 linear ramp across the incident window, 0 outside."""
    span = (np.datetime64(inc.end) - np.datetime64(inc.start)).astype(int) + 1
    days = (local_dates - np.datetime64(inc.start)).astype("timedelta64[D]").astype(int)
    p = np.clip((days + 1) / span, 0, 1)
    return np.where(_active(inc, local_dates), p, 0.0)


def simulate(st: Station, start: str, end: str, rng: np.random.Generator,
             weather_file: Path | None = None) -> pd.DataFrame:
    idx_local = pd.date_range(pd.Timestamp(start, tz=TZ),
                              pd.Timestamp(end, tz=TZ) + pd.Timedelta(days=1),
                              freq=f"{STEP_MIN}min", inclusive="left")
    idx = idx_local.tz_convert("UTC")
    n = len(idx)
    local_dates = idx_local.tz_localize(None).normalize().to_numpy().astype("datetime64[D]")
    period = classify(idx_local)
    temp = _temperature(weather_file, idx, st.latitude)
    incidents = [i for i in INCIDENTS if i.station_code == st.station_code]

    # ---- demand -------------------------------------------------------------------------
    hour_f = idx_local.hour.to_numpy() + idx_local.minute.to_numpy() / 60
    weekend = idx_local.dayofweek.to_numpy() >= 5
    prof = np.where(weekend, np.interp(hour_f, np.arange(25), np.r_[DIURNAL_WEEKEND, DIURNAL_WEEKEND[0]]),
                    np.interp(hour_f, np.arange(25), np.r_[DIURNAL, DIURNAL[0]]))
    daily_temp = pd.Series(temp, index=idx).rolling("24h").mean().to_numpy()
    temp_effect = np.clip(1 + 0.022 * (daily_temp - 17), 0.85, 1.45)
    noise = np.empty(n)
    noise[0] = 0
    eps = rng.normal(0, 0.018, n)
    for i in range(1, n):
        noise[i] = 0.97 * noise[i - 1] + eps[i]
    demand = st.mean_demand_m3h * prof * temp_effect * (1 + noise)
    for inc in incidents:
        if inc.anomaly_type == "leak":
            # bursts ramp up over two days, then stay until repaired
            ramp = np.clip(_progress(inc, local_dates) * 20, 0, 1)
            demand = demand + inc.magnitude * ramp
    demand = np.clip(demand, 0, None)

    # ---- per-step state modifiers -------------------------------------------------------
    pumps = list(st.pump_codes)
    degr = {p: np.zeros(n) for p in pumps}
    unavailable = {p: np.zeros(n, dtype=bool) for p in pumps}
    sched_fault = np.zeros(n, dtype=bool)
    for inc in incidents:
        if inc.anomaly_type == "pump_degradation":
            degr[inc.pump_code] = inc.magnitude * _progress(inc, local_dates)
        elif inc.anomaly_type == "pump_unavailable":
            unavailable[inc.pump_code] = _active(inc, local_dates)
        elif inc.anomaly_type == "scheduling_fault":
            sched_fault |= _active(inc, local_dates)

    # ---- hydraulics ---------------------------------------------------------------------
    qp, hp = st.pump_rated_flow_m3h, st.pump_rated_head_m
    h0 = 1.30 * hp
    kp = (h0 - hp) / qp**2
    # system curve: the duty pumps together operate at their best efficiency point
    r = (hp - st.static_head_m) / (st.duty_pumps * qp) ** 2

    @lru_cache(maxsize=20000)
    def operating_point(running: tuple[tuple[str, float], ...], level: float):
        """(per-pump flow m3/h, head m, per-pump power kW) for the running set."""
        hs = st.static_head_m + level
        h0s = [h0 * (1 - 0.5 * d) for _, d in running]
        lo, hi = hs, max(h0s)
        for _ in range(40):                       # bisection on the common head
            h = (lo + hi) / 2
            q = sum(np.sqrt(max(a - h, 0) / kp) for a in h0s)
            if hs + r * q**2 > h:      # system needs more head than assumed
                lo = h
            else:
                hi = h
        h = (lo + hi) / 2
        flows, powers = [], []
        for (_, d), a in zip(running, h0s, strict=True):
            qi = float(np.sqrt(max(a - h, 0) / kp))
            eta = st.pump_efficiency_bep * max(0.35, 1 - 0.9 * ((qi - qp) / qp) ** 2) * (1 - d)
            flows.append(qi)
            powers.append(9.81 * (qi / 3600) * h / (eta * ETA_MOTOR))
        return flows, h, powers

    level = np.empty(n)
    flow = np.zeros(n)
    head = np.empty(n)
    power = np.zeros(n)
    run = {p: np.zeros(n, dtype=np.int8) for p in pumps}
    h = 3.5
    k = 0
    dt_h = STEP_MIN / 60
    day_index = (local_dates - local_dates[0]).astype(int)
    for i in range(n):
        start_lvl, stop_lvl = (SETPOINTS_FAULT if sched_fault[i] else SETPOINTS)[period[i]]
        avail = [p for p in pumps if not unavailable[p][i]]
        max_k = min(st.duty_pumps, len(avail))
        if k == 0:
            if h < start_lvl:
                k = 2 if (max_k >= 2 and h < start_lvl - 0.7) else 1
        else:
            if h >= stop_lvl:
                k = 0
            elif k < max_k and h < start_lvl - 0.7:
                k += 1
        k = min(k, max_k)
        if k:
            # lead pump rotates daily among the available pumps
            rot = day_index[i] % len(avail)
            chosen = (avail[rot:] + avail[:rot])[:k]
            key = tuple((p, round(float(degr[p][i]), 3)) for p in chosen)
            flows, hd, pw = operating_point(key, round(h, 1))
            for p in chosen:
                run[p][i] = 1
            q_tot = sum(flows)
            flow[i], head[i], power[i] = q_tot, hd, sum(pw)
        else:
            head[i] = st.static_head_m + h          # check valve closed: tank column
        level[i] = h
        h = float(np.clip(h + (flow[i] - demand[i]) * dt_h / st.tank_area_m2,
                          LEVEL_MIN, LEVEL_MAX))

    df = pd.DataFrame({
        "ts_utc": idx, "tariff_period": period, "temperature_c": temp,
        "demand_true_m3h": demand, "flow_true_m3h": flow, "head_true_m": head,
        "level_true_m": level, "power_true_kw": power,
    })
    for p in pumps:
        df[f"run_{p}"] = run[p]
    return df


def measure(st: Station, df: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """What the datalogger records: sensor noise, drift, frozen values, a wrong CT ratio."""
    n = len(df)
    local_dates = (df["ts_utc"].dt.tz_convert(TZ).dt.tz_localize(None)
                   .dt.normalize().to_numpy().astype("datetime64[D]"))
    flow = df["flow_true_m3h"].to_numpy() * (1 + rng.normal(0, 0.006, n))
    pressure = df["head_true_m"].to_numpy() / 10.197 + rng.normal(0, 0.03, n)
    level = df["level_true_m"].to_numpy() + rng.normal(0, 0.01, n)
    power = df["power_true_kw"].to_numpy() * (1 + rng.normal(0, 0.008, n))
    for inc in INCIDENTS:
        if inc.station_code != st.station_code:
            continue
        if inc.anomaly_type == "flow_sensor_drift":
            flow = flow * (1 - inc.magnitude * _progress(inc, local_dates))
        elif inc.anomaly_type == "power_meter_scaling":
            power = np.where(_active(inc, local_dates), power * inc.magnitude, power)
        elif inc.anomaly_type == "sensor_flatline":
            act = np.flatnonzero(_active(inc, local_dates))
            if len(act):
                flow[act] = flow[act[0] - 1]
    out = df[["ts_utc"]].copy()
    out["flow_m3h"] = np.round(np.clip(flow, 0, None), 2)
    out["pressure_bar"] = np.round(pressure, 3)
    out["level_m"] = np.round(level, 3)
    out["power_kw"] = np.round(np.clip(power, 0, None), 2)
    for p in st.pump_codes:
        out[f"run_{p}"] = df[f"run_{p}"]
    # communication losses: the logger buffer overflowed, rows are simply missing
    keep = np.ones(n, dtype=bool)
    for _ in range(rng.integers(4, 9)):
        a = rng.integers(0, n - 500)
        keep[a:a + rng.integers(12, 400)] = False
    return out[keep].reset_index(drop=True)


def grid_meter(st: Station, df: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """15-minute load curve from the distribution operator's meter (kWh, kvarh)."""
    local = df["ts_utc"].dt.tz_convert(TZ)
    month = local.dt.month.to_numpy()
    aux = st.aux_load_kw * (1 + 0.6 * np.isin(month, [6, 7, 8, 9]))   # summer HVAC
    p_total = df["power_true_kw"].to_numpy() + aux + rng.normal(0, 0.05, len(df))
    tan_phi = np.full(len(df), 0.16)
    local_dates = local.dt.tz_localize(None).dt.normalize().to_numpy().astype("datetime64[D]")
    for inc in INCIDENTS:
        if inc.station_code == st.station_code and inc.anomaly_type == "capacitor_bank_failure":
            tan_phi = np.where(_active(inc, local_dates), 0.62, tan_phi)
    q_kvar = df["power_true_kw"].to_numpy() * tan_phi + aux * 0.25
    m = pd.DataFrame({"ts_utc": df["ts_utc"], "kw": p_total, "kvar": q_kvar})
    m = m.set_index("ts_utc").resample("15min").mean()
    out = pd.DataFrame({
        "interval_start_utc": m.index,
        "kwh": np.round(m["kw"].to_numpy() * 0.25, 3),
        "kvarh": np.round(m["kvar"].to_numpy() * 0.25, 3),
        "reading_type": "R",
    })
    # meter communication failures: the operator fills the gap with an estimate ("E")
    for _ in range(rng.integers(1, 4)):
        a = int(rng.integers(96, len(out) - 200))
        length = int(rng.integers(8, 40))
        out.loc[a:a + length - 1, "kwh"] = out["kwh"].to_numpy()[a - 96:a - 96 + length]
        out.loc[a:a + length - 1, "kvarh"] = out["kvarh"].to_numpy()[a - 96:a - 96 + length]
        out.loc[a:a + length - 1, "reading_type"] = "E"
    return out
