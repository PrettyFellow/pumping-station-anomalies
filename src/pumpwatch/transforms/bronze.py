"""Bronze: every landing format read into a typed table, plus lineage. No business rules.

Raw values stay raw (strings with decimal commas stay strings) so bronze can always be
replayed into silver if a rule changes.
"""
from __future__ import annotations

from pathlib import Path

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql import types as T

from pumpwatch.transforms.common import with_lineage

VENDOR_B_SCHEMA = T.StructType([
    T.StructField("ts", T.LongType()),
    T.StructField("tag", T.StringType()),
    T.StructField("v", T.DoubleType()),
    T.StructField("q", T.IntegerType()),
])


def datalogger_vendor_a(spark: SparkSession, landing: Path) -> DataFrame:
    """Wide CSV per station; pump columns differ per station, so read per folder and union."""
    frames = []
    for station_dir in sorted((landing / "datalogger" / "vendor_a").glob("EE*")):
        df = (spark.read.option("header", True).option("sep", ";").option("comment", "#")
              .option("inferSchema", False).csv(str(station_dir / "*.csv")))
        pump_cols = [c for c in df.columns if c.startswith("B")]
        # one row per timestamp, pumps as a map: the schema stays fixed across stations
        df = df.select(
            F.lit(station_dir.name).alias("station_code"), "Data", "Hora", "Caudal_m3h",
            "Pressao_bar", "Nivel_m", "Potencia_kW",
            F.create_map(*[x for p in pump_cols for x in (F.lit(p), F.col(p))]).alias("pumps"),
            "_metadata",
        )
        frames.append(with_lineage(df).drop("_metadata"))
    out = frames[0]
    for f in frames[1:]:
        out = out.unionByName(f)
    return out


def datalogger_vendor_b(spark: SparkSession, landing: Path) -> DataFrame:
    df = spark.read.schema(VENDOR_B_SCHEMA).json(
        str(landing / "datalogger" / "vendor_b" / "*" / "*.jsonl"))
    return with_lineage(df.select("*", "_metadata")).drop("_metadata")


def meter_load_curve(spark: SparkSession, landing: Path) -> DataFrame:
    df = (spark.read.option("header", True).option("sep", ";").option("inferSchema", False)
          .csv(str(landing / "meter" / "*.csv")))
    return with_lineage(df.select("*", "_metadata")).drop("_metadata")


def invoices(spark: SparkSession, landing: Path, supplier: str) -> DataFrame:
    """Whole JSON documents; the two suppliers use different field names (harmonised in silver)."""
    df = spark.read.option("multiLine", True).json(str(landing / "invoices" / supplier / "*.json"))
    return with_lineage(df.select("*", "_metadata")).drop("_metadata")


def omie_prices(spark: SparkSession, landing: Path) -> DataFrame:
    """'YYYY;MM;DD;period;price_pt;price_es;' lines; header and footer lines are dropped."""
    raw = spark.read.text(str(landing / "omie" / "marginalpdbcpt_*.1"))
    parts = F.split(F.col("value"), ";")
    df = (raw.filter(F.col("value").rlike(r"^\d{4};"))
          .select(parts.getItem(0).cast("int").alias("year"),
                  parts.getItem(1).cast("int").alias("month"),
                  parts.getItem(2).cast("int").alias("day"),
                  parts.getItem(3).cast("int").alias("period"),
                  parts.getItem(4).cast("double").alias("price_pt_eur_mwh"),
                  "_metadata"))
    return with_lineage(df).drop("_metadata")


def weather(spark: SparkSession, landing: Path) -> DataFrame:
    """Open-Meteo returns parallel arrays: zip them and explode to one row per hour."""
    df = spark.read.option("multiLine", True).json(str(landing / "weather" / "weather_*.json"))
    h = df.select(
        F.regexp_extract(F.col("_metadata.file_name"), r"weather_(EE\d+)_", 1)
        .alias("station_code"),
        F.explode(F.arrays_zip("hourly.time", "hourly.temperature_2m", "hourly.precipitation",
                               "hourly.relative_humidity_2m")).alias("z"),
        "_metadata",
    )
    out = h.select("station_code",
                   F.col("z.time").alias("time_utc"),
                   F.col("z.temperature_2m").alias("temperature_c"),
                   F.col("z.precipitation").alias("precipitation_mm"),
                   F.col("z.relative_humidity_2m").alias("relative_humidity_pct"),
                   "_metadata")
    return with_lineage(out).drop("_metadata")


def holidays(spark: SparkSession, landing: Path) -> DataFrame:
    df = spark.read.option("multiLine", True).json(str(landing / "holidays" / "*.json"))
    return with_lineage(df.select("date", "localName", "name", "global", "_metadata")
                        ).drop("_metadata")


def csv_table(spark: SparkSession, path: Path) -> DataFrame:
    df = spark.read.option("header", True).option("inferSchema", True).csv(str(path))
    return with_lineage(df.select("*", "_metadata")).drop("_metadata")
