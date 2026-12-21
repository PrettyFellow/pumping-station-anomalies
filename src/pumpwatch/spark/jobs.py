"""Spark jobs: landing -> bronze -> silver (+ quarantine).

Locally every table is a parquet folder under data/<layer>/<table>. On Databricks the same
transforms write Delta tables in Unity Catalog (see databricks/notebooks/).
"""
from __future__ import annotations

import logging
import os
from collections.abc import Callable

from pyspark.sql import DataFrame, SparkSession

from pumpwatch.config import Config
from pumpwatch.transforms import bronze as B
from pumpwatch.transforms import silver as S

log = logging.getLogger(__name__)


class Writer:
    """parquet folders (local) or Delta tables `catalog.schema_<layer>.<name>` (Databricks)."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.catalog = os.environ.get("PUMPWATCH_UC_CATALOG")   # set on Databricks only

    def write(self, df: DataFrame, layer: str, name: str) -> int:
        if self.catalog:
            df.write.format("delta").mode("overwrite").option("overwriteSchema", True) \
                .saveAsTable(f"{self.catalog}.pumpwatch_{layer}.{name}")
            return df.sparkSession.table(f"{self.catalog}.pumpwatch_{layer}.{name}").count()
        path = getattr(self.cfg.paths, layer) / name
        df.write.mode("overwrite").parquet(str(path))
        n = df.sparkSession.read.parquet(str(path)).count()
        log.info("%s.%s: %d rows", layer, name, n)
        return n

    def read(self, spark: SparkSession, layer: str, name: str) -> DataFrame:
        if self.catalog:
            return spark.table(f"{self.catalog}.pumpwatch_{layer}.{name}")
        return spark.read.parquet(str(getattr(self.cfg.paths, layer) / name))


def run_bronze(spark: SparkSession, cfg: Config) -> dict[str, int]:
    w, lz = Writer(cfg), cfg.paths.landing
    tables: dict[str, Callable[[], DataFrame]] = {
        "datalogger_vendor_a": lambda: B.datalogger_vendor_a(spark, lz),
        "datalogger_vendor_b": lambda: B.datalogger_vendor_b(spark, lz),
        "meter_load_curve": lambda: B.meter_load_curve(spark, lz),
        "invoices_alfa": lambda: B.invoices(spark, lz, "ALFA"),
        "invoices_beta": lambda: B.invoices(spark, lz, "BETA"),
        "omie_prices": lambda: B.omie_prices(spark, lz),
        "weather_hourly": lambda: B.weather(spark, lz),
        "holidays": lambda: B.holidays(spark, lz),
        "stations": lambda: B.csv_table(spark, lz / "assets" / "stations.csv"),
        "pumps": lambda: B.csv_table(spark, lz / "assets" / "pumps.csv"),
        "contracts": lambda: B.csv_table(spark, lz / "contracts" / "contracts.csv"),
        "gt_incidents": lambda: B.csv_table(spark, lz / "ground_truth" / "incidents.csv"),
        "gt_billing_errors": lambda: B.csv_table(spark, lz / "ground_truth" / "billing_errors.csv"),
    }
    return {name: w.write(build(), "bronze", name) for name, build in tables.items()}


def run_silver(spark: SparkSession, cfg: Config) -> dict[str, int]:
    w = Writer(cfg)
    rd = lambda name: w.read(spark, "bronze", name)   # noqa: E731
    stats: dict[str, int] = {}

    a_ok, a_bad = S.telemetry_vendor_a(rd("datalogger_vendor_a"))
    b_ok, b_bad = S.telemetry_vendor_b(rd("datalogger_vendor_b"))
    stats["telemetry_5min"] = w.write(S.telemetry(a_ok, b_ok).drop("pumps"), "silver",
                                      "telemetry_5min")
    stats["pump_status_5min"] = w.write(S.pump_status(S.telemetry(a_ok, b_ok)), "silver",
                                        "pump_status_5min")
    stats["q_telemetry"] = w.write(
        a_bad.drop("pumps").unionByName(b_bad.drop("pumps"), allowMissingColumns=True),
        "quarantine", "telemetry")

    m_ok, m_bad = S.meter(rd("meter_load_curve"))
    stats["meter_15min"] = w.write(m_ok, "silver", "meter_15min")
    stats["q_meter"] = w.write(m_bad, "quarantine", "meter")

    ha, la = S.invoices_alfa(rd("invoices_alfa"))
    hb, lb = S.invoices_beta(rd("invoices_beta"))
    h, ln, h_bad = S.invoice_validation(ha.unionByName(hb), la.unionByName(lb))
    stats["invoice_header"] = w.write(h, "silver", "invoice_header")
    stats["invoice_line"] = w.write(ln, "silver", "invoice_line")
    stats["q_invoices"] = w.write(h_bad, "quarantine", "invoices")

    stats["market_price_15min"] = w.write(S.market_prices(rd("omie_prices")), "silver",
                                          "market_price_15min")
    stats["weather_hourly"] = w.write(S.weather(rd("weather_hourly")), "silver", "weather_hourly")
    stats["holidays"] = w.write(S.holidays(rd("holidays")), "silver", "holidays")
    for ref in ("stations", "pumps", "contracts", "gt_incidents", "gt_billing_errors"):
        stats[ref] = w.write(rd(ref).drop("_source_file", "_ingested_at"), "silver", ref)
    return stats
