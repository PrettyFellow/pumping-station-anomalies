# Databricks notebook source
# Shared setup: make the repo's src/ importable and point the pipeline at Unity Catalog.
import os
import sys

dbutils.widgets.text("catalog", "workspace")  # noqa: F821
CATALOG = dbutils.widgets.get("catalog")  # noqa: F821
REPO = os.path.abspath(os.path.join(os.getcwd(), "..", ".."))
sys.path.insert(0, os.path.join(REPO, "src"))

os.environ["PUMPWATCH_UC_CATALOG"] = CATALOG
# files (landing zone) live in a Unity Catalog volume
os.environ["PUMPWATCH_DATA_DIR"] = f"/Volumes/{CATALOG}/pumpwatch_landing/files"
for schema in ("pumpwatch_landing", "pumpwatch_bronze", "pumpwatch_silver",
               "pumpwatch_quarantine", "pumpwatch_detections"):
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS {CATALOG}.{schema}")  # noqa: F821
spark.sql(f"CREATE VOLUME IF NOT EXISTS {CATALOG}.pumpwatch_landing.files")  # noqa: F821
