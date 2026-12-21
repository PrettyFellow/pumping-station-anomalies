"""One place to build the SparkSession, locally or on Databricks."""
from __future__ import annotations

import os

from pyspark.sql import SparkSession


def get_spark(app_name: str = "pumpwatch") -> SparkSession:
    active = SparkSession.getActiveSession()
    if active is not None:            # Databricks: reuse the cluster's session
        return active
    spark = (
        SparkSession.builder.appName(app_name)
        .master(os.environ.get("SPARK_MASTER", "local[4]"))
        .config("spark.driver.memory", os.environ.get("SPARK_DRIVER_MEMORY", "1536m"))
        # Every timestamp in silver is UTC; local time is derived explicitly where needed.
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", os.environ.get("SPARK_SHUFFLE_PARTITIONS", "8"))
        .config("spark.sql.parquet.outputTimestampType", "TIMESTAMP_MICROS")
        .config("spark.ui.showConsoleProgress", "false")
        .getOrCreate()
    )
    # glob paths make Spark log a harmless "no metadata directory" stack trace per read
    spark.sparkContext.setLogLevel("ERROR")
    return spark
