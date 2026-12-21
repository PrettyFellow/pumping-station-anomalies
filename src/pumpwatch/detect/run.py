"""Run the detectors against the warehouse and write the results for dbt (tag:anomaly).

Rule detectors (operational.py) name the anomaly; an Isolation Forest over the same daily
features is added as an unsupervised second opinion that can surface what no rule covers.
"""
from __future__ import annotations

import logging
import os

import duckdb
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from pumpwatch.config import Config
from pumpwatch.detect.operational import detect_station

log = logging.getLogger(__name__)

IF_FEATURES = ["specific_energy_kwh_m3", "grid_tan_phi", "logger_to_grid_ratio", "ponta_share",
               "night_ratio", "pump_run_hours", "avg_pressure_bar", "flat_flow_intervals",
               "logger_completeness"]


DAILY_SQL = """
    select s.station_code, f.*
    from {core}.fct_station_daily f join {core}.dim_station s using (station_key)
    order by 1, local_date"""
PUMPS_SQL = """
    select p.station_code, p.pump_code, f.*
    from {core}.fct_pump_daily f join {core}.dim_pump p using (pump_key)
    order by 1, 2, local_date"""


def _catalog() -> str | None:
    return os.environ.get("PUMPWATCH_UC_CATALOG")      # set on Databricks only


def load(cfg: Config) -> tuple[pd.DataFrame, pd.DataFrame]:
    if _catalog():
        from pumpwatch.spark.session import get_spark
        spark, core = get_spark(), f"{_catalog()}.core"
        daily = spark.sql(DAILY_SQL.format(core=core)).toPandas()
        pumps = spark.sql(PUMPS_SQL.format(core=core)).toPandas()
        for df in (daily, pumps):
            df["local_date"] = pd.to_datetime(df["local_date"])
        return daily, pumps
    con = duckdb.connect(str(cfg.paths.warehouse), read_only=True)
    try:
        daily = con.sql(DAILY_SQL.format(core="core")).df()
        pumps = con.sql(PUMPS_SQL.format(core="core")).df()
    finally:
        con.close()
    for df in (daily, pumps):
        df["local_date"] = pd.to_datetime(df["local_date"])
    return daily, pumps


def isolation_forest(daily: pd.DataFrame, seed: int = 42) -> pd.DataFrame:
    """Per-station standardised features, one model across stations; score in [0, 1]."""
    df = daily.copy()
    df["night_ratio"] = df["avg_night_demand_m3h"] / (df["demand_m3"] / 24)
    feats = df[IF_FEATURES].astype(float)
    # standardise within each station with median / IQR so stations are comparable
    g = feats.groupby(df["station_code"])
    z = (feats - g.transform("median")) / (g.transform(lambda s: s.quantile(.75) - s.quantile(.25))
                                           .replace(0, np.nan))
    z = z.fillna(0).clip(-20, 20)
    model = IsolationForest(n_estimators=300, contamination=0.04, random_state=seed)
    model.fit(z)
    raw = -model.score_samples(z)
    out = df[["station_code", "local_date"]].copy()
    out["iforest_score"] = (raw - raw.min()) / (raw.max() - raw.min())
    out["iforest_flag"] = model.predict(z) == -1
    # which feature pushed the day out the most: a hint for the operator
    out["iforest_top_feature"] = z.abs().idxmax(axis=1)
    return out


def run_detection(cfg: Config) -> dict[str, int]:
    daily, pumps = load(cfg)
    events, scores = [], []
    for st, g in daily.groupby("station_code"):
        ev, sc = detect_station(st, g, pumps[pumps["station_code"] == st])
        events += ev
        scores.append(sc)
    ev = pd.DataFrame(events, columns=[
        "station_code", "pump_code", "anomaly_type", "detector", "start_date", "end_date", "days",
        "max_z", "mean_rel_change", "evidence"])
    sc = pd.concat(scores, ignore_index=True)
    iso = isolation_forest(daily, cfg.synthetic["seed"])
    sc = sc.merge(iso, on=["station_code", "local_date"], how="left")

    if _catalog():
        from pumpwatch.spark.session import get_spark
        spark = get_spark()
        for name, df in (("operational_events", ev), ("daily_scores", sc)):
            spark.createDataFrame(df).write.mode("overwrite").option("overwriteSchema", True) \
                .saveAsTable(f"{_catalog()}.pumpwatch_detections.{name}")
        return {"events": len(ev), "scored_days": len(sc)}
    out = cfg.paths.root / "detections"
    out.mkdir(parents=True, exist_ok=True)
    ev.to_parquet(out / "operational_events.parquet", index=False)
    sc.to_parquet(out / "daily_scores.parquet", index=False)
    log.info("detections: %d events, %d scored days", len(ev), len(sc))
    return {"events": len(ev), "scored_days": len(sc)}
