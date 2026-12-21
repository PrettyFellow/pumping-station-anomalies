# Databricks notebook source
# MAGIC %run ./_setup

# COMMAND ----------
# Same transforms as local; the Writer switches to Delta tables in Unity Catalog because
# PUMPWATCH_UC_CATALOG is set.
from pumpwatch.config import load_config
from pumpwatch.spark.jobs import run_bronze, run_silver

cfg = load_config()
display(run_bronze(spark, cfg))  # noqa: F821
display(run_silver(spark, cfg))  # noqa: F821

# COMMAND ----------
# MAGIC %sql
# MAGIC -- Delta gives history and time travel for free: what changed in the last run?
# MAGIC DESCRIBE HISTORY pumpwatch_silver.invoice_header
