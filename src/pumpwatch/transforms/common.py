"""Small helpers shared by the bronze and silver transforms."""
from __future__ import annotations

from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F


def pt_decimal(col: str | Column) -> Column:
    """'1.234,56' or '1234,56' -> 1234.56 (Portuguese number format)."""
    c = F.col(col) if isinstance(col, str) else col
    return F.regexp_replace(F.regexp_replace(c, r"\.", ""), ",", ".").cast("double")


def with_lineage(df: DataFrame) -> DataFrame:
    return (df.withColumn("_source_file", F.col("_metadata.file_name"))
              .withColumn("_ingested_at", F.current_timestamp()))


def split_valid(df: DataFrame, rules: dict[str, Column]) -> tuple[DataFrame, DataFrame]:
    """Apply named rules (True = row is BAD). Returns (valid, quarantined with reason).

    Rows are never dropped silently: every rejected row keeps the first rule it failed.
    """
    reason = F.lit(None).cast("string")
    for name, bad in reversed(list(rules.items())):
        reason = F.when(F.coalesce(bad, F.lit(False)), F.lit(name)).otherwise(reason)
    tagged = df.withColumn("_reject_reason", reason)
    valid = tagged.filter(F.col("_reject_reason").isNull()).drop("_reject_reason")
    bad = tagged.filter(F.col("_reject_reason").isNotNull())
    return valid, bad


def local_day_start_utc(local_date: Column, tz: str = "Europe/Lisbon") -> Column:
    """Local midnight of a date, as a UTC timestamp (handles DST correctly)."""
    return F.to_utc_timestamp(local_date.cast("timestamp"), tz)
